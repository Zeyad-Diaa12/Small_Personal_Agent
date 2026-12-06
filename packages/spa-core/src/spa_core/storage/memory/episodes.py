"""Episodic error-fix and task-lesson store in ``memory.db`` (ADR-0046, ADR-0047)."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import (
    EPISODES_PROMPT_CHARS,
    MAX_EPISODES_RECALL,
    check_episode_text,
    check_text,
    fts_query,
)
from spa_core.storage.memory.undo import UndoStack

MAX_FAILED_APPLICATIONS = 2


class EpisodeStore:
    """Stores learned error fixes and cross-chat task lessons with FTS5 search and decay."""

    def __init__(
        self, db: sqlite3.Connection, lock: threading.Lock, fts: bool, undo: UndoStack
    ) -> None:
        self._db = db
        self._lock = lock
        self._fts = fts
        self._undo = undo

    def save_error_fix(
        self,
        *,
        tool: str,
        error_signature: str,
        task_summary: str,
        lesson: str,
        source: str = "learned",
    ) -> int:
        """Save or update an error fix for ``(tool, error_signature)`` with Undo support."""
        tool_clean = check_text(tool, 80)
        sig_clean = check_text(error_signature, 160)
        summary_clean = check_text(task_summary or sig_clean, 200)
        lesson_clean = check_episode_text(lesson, kind="error_fix")
        now = utc_now()
        with self._lock:
            existing = self._db.execute(
                "SELECT id, task_summary, lesson, active, failures FROM episodes "
                "WHERE kind = 'error_fix' AND tool = ? AND error_signature = ?",
                (tool_clean, sig_clean),
            ).fetchone()
            if existing is not None:
                ep_id = int(existing[0])
                old_summary, old_lesson = str(existing[1]), str(existing[2])
                old_active, old_failures = int(existing[3]), int(existing[4])
                self._db.execute(
                    "UPDATE episodes SET task_summary = ?, lesson = ?, source = ?, created = ?, "
                    "failures = 0, active = 1 WHERE id = ?",
                    (summary_clean, lesson_clean, source, now, ep_id),
                )
                if self._fts:
                    self._fts_replace(
                        ep_id,
                        (tool_clean, sig_clean, old_summary, old_lesson),
                        (tool_clean, sig_clean, summary_clean, lesson_clean),
                    )
                self._db.commit()
                self._undo.record(
                    "episode_saved",
                    episode_id=ep_id,
                    text=lesson_clean,
                    tool=tool_clean,
                    learned=True,
                    undo=lambda: self._restore_fix(
                        ep_id,
                        tool_clean,
                        sig_clean,
                        old_summary,
                        old_lesson,
                        old_active,
                        old_failures,
                    ),
                )
                return ep_id

            cur = self._db.execute(
                "INSERT INTO episodes "
                "(kind, tool, error_signature, task_summary, lesson, outcome, source, created, "
                "uses, failures, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 1)",
                (
                    "error_fix",
                    tool_clean,
                    sig_clean,
                    summary_clean,
                    lesson_clean,
                    "fixed",
                    source,
                    now,
                ),
            )
            ep_id = int(cur.lastrowid or 0)
            if self._fts:
                self._db.execute(
                    "INSERT INTO episodes_fts(rowid, tool, error_signature, task_summary, lesson) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (ep_id, tool_clean, sig_clean, summary_clean, lesson_clean),
                )
            self._db.commit()
        self._undo.record(
            "episode_saved",
            episode_id=ep_id,
            text=lesson_clean,
            tool=tool_clean,
            learned=True,
            undo=lambda: self.delete(ep_id),
        )
        return ep_id

    def save_lesson(
        self,
        *,
        task_summary: str,
        lesson: str,
        tool: str = "",
        source: str = "learned",
    ) -> int:
        """Save a concise cross-chat workflow lesson (deduplicated case-insensitively)."""
        tool_clean = check_text(tool, 80) if tool else ""
        summary_clean = check_text(task_summary, 200)
        lesson_clean = check_episode_text(lesson, kind="lesson")
        now = utc_now()
        with self._lock:
            same = self._db.execute(
                "SELECT id FROM episodes WHERE kind = 'lesson' AND lower(lesson) = lower(?)",
                (lesson_clean,),
            ).fetchone()
            if same is not None:
                return int(same[0])
            cur = self._db.execute(
                "INSERT INTO episodes "
                "(kind, tool, error_signature, task_summary, lesson, outcome, source, created, "
                "uses, failures, active) VALUES (?, ?, '', ?, ?, 'ok', ?, ?, 0, 0, 1)",
                ("lesson", tool_clean, summary_clean, lesson_clean, source, now),
            )
            ep_id = int(cur.lastrowid or 0)
            if self._fts:
                self._db.execute(
                    "INSERT INTO episodes_fts(rowid, tool, error_signature, task_summary, lesson) "
                    "VALUES (?, ?, '', ?, ?)",
                    (ep_id, tool_clean, summary_clean, lesson_clean),
                )
            self._db.commit()
        self._undo.record(
            "episode_saved",
            episode_id=ep_id,
            text=lesson_clean,
            tool=tool_clean,
            learned=True,
            undo=lambda: self.delete(ep_id),
        )
        return ep_id

    def find_fix(
        self, tool: str, error_signature: str, error_text: str = ""
    ) -> dict[str, Any] | None:
        """Find the best active error fix: exact ``(tool, error_signature)`` first, then FTS5."""
        with self._lock:
            row = self._db.execute(
                "SELECT id, kind, tool, error_signature, task_summary, lesson, outcome, source, "
                "created, uses, failures, active FROM episodes "
                "WHERE kind = 'error_fix' AND active = 1 AND tool = ? AND error_signature = ? "
                "ORDER BY uses DESC, id DESC LIMIT 1",
                (tool, error_signature),
            ).fetchone()
            if row is None and error_text:
                row = self._fts_find_fix_locked(tool, error_text)
            if row is None:
                return None
            ep = self._row_to_dict(row)
            self._db.execute("UPDATE episodes SET uses = uses + 1 WHERE id = ?", (ep["id"],))
            self._db.commit()
            ep["uses"] += 1
            return ep

    def mark_outcome(self, episode_id: int, *, succeeded: bool) -> None:
        """Update failure count for an applied fix; auto-deactivate after 2 failed uses."""
        with self._lock:
            row = self._db.execute(
                "SELECT failures FROM episodes WHERE id = ?", (episode_id,)
            ).fetchone()
            if row is None:
                return
            if succeeded:
                self._db.execute("UPDATE episodes SET failures = 0 WHERE id = ?", (episode_id,))
            else:
                fails = int(row[0]) + 1
                active = 0 if fails >= MAX_FAILED_APPLICATIONS else 1
                self._db.execute(
                    "UPDATE episodes SET failures = ?, active = ? WHERE id = ?",
                    (fails, active, episode_id),
                )
            self._db.commit()

    def recall_lessons(
        self,
        instruction: str,
        *,
        limit: int = MAX_EPISODES_RECALL,
        max_chars: int = EPISODES_PROMPT_CHARS,
    ) -> list[dict[str, Any]]:
        """Retrieve up to ``limit`` active episodic lessons matching ``instruction``."""
        terms = fts_query(instruction)
        if terms is None:
            return []
        candidates: list[dict[str, Any]] = []
        if self._fts:
            try:
                with self._lock:
                    ids = [
                        int(r[0])
                        for r in self._db.execute(
                            "SELECT rowid FROM episodes_fts WHERE episodes_fts MATCH ? "
                            "ORDER BY bm25(episodes_fts) LIMIT ?",
                            (terms, limit * 3),
                        )
                    ]
                by_id = {e["id"]: e for e in self.list(active_only=True)}
                candidates = [by_id[i] for i in ids if i in by_id]
            except sqlite3.OperationalError:
                candidates = []
        if not candidates:
            words = [w.strip('"') for w in terms.split(" OR ")]
            scored = []
            for ep in self.list(active_only=True):
                hay = f"{ep['tool']} {ep['task_summary']} {ep['lesson']}".casefold()
                score = sum(w in hay for w in words)
                if score > 0:
                    scored.append((score, ep))
            candidates = [ep for _, ep in sorted(scored, key=lambda x: -x[0])]
        picked: list[dict[str, Any]] = []
        total = 0
        for ep in candidates:
            line = ep["lesson"]
            if total + len(line) + 4 > max_chars and picked:
                break
            if len(line) > max_chars:
                continue
            picked.append(ep)
            total += len(line) + 4
            if len(picked) >= limit:
                break
        if picked:
            with self._lock:
                for ep in picked:
                    self._db.execute(
                        "UPDATE episodes SET uses = uses + 1 WHERE id = ?", (ep["id"],)
                    )
                self._db.commit()
        return picked

    def list(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, kind, tool, error_signature, task_summary, lesson, outcome, source, "
            "created, uses, failures, active FROM episodes "
        )
        if active_only:
            sql += "WHERE active = 1 "
        sql += "ORDER BY id DESC"
        with self._lock:
            rows = self._db.execute(sql).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def delete(self, episode_id: int) -> bool:
        with self._lock:
            row = self._db.execute(
                "SELECT tool, error_signature, task_summary, lesson FROM episodes WHERE id = ?",
                (episode_id,),
            ).fetchone()
            if row is None:
                return False
            self._db.execute("DELETE FROM episodes WHERE id = ?", (episode_id,))
            if self._fts:
                self._fts_replace(
                    episode_id, (str(row[0]), str(row[1]), str(row[2]), str(row[3])), None
                )
            self._db.commit()
        return True

    def clear(self) -> None:
        self._db.execute("DELETE FROM episodes")
        if self._fts:
            self._db.execute("INSERT INTO episodes_fts(episodes_fts) VALUES ('rebuild')")

    def _fts_find_fix_locked(self, tool: str, error_text: str) -> Any | None:
        terms = fts_query(error_text)
        if terms is None:
            return None
        if self._fts:
            try:
                ids = [
                    int(r[0])
                    for r in self._db.execute(
                        "SELECT rowid FROM episodes_fts WHERE episodes_fts MATCH ? "
                        "ORDER BY bm25(episodes_fts) LIMIT 6",
                        (terms,),
                    )
                ]
                for ep_id in ids:
                    row = self._db.execute(
                        "SELECT id, kind, tool, error_signature, task_summary, lesson, outcome, "
                        "source, created, uses, failures, active FROM episodes "
                        "WHERE id = ? AND kind = 'error_fix' AND active = 1 AND tool = ?",
                        (ep_id, tool),
                    ).fetchone()
                    if row is not None:
                        return row
            except sqlite3.OperationalError:
                pass
        return None

    def _restore_fix(
        self,
        ep_id: int,
        tool: str,
        sig: str,
        old_summary: str,
        old_lesson: str,
        old_active: int,
        old_failures: int,
    ) -> None:
        with self._lock:
            cur = self._db.execute(
                "SELECT task_summary, lesson FROM episodes WHERE id = ?", (ep_id,)
            ).fetchone()
            if cur is None:
                return
            self._db.execute(
                "UPDATE episodes SET task_summary = ?, lesson = ?, active = ?, failures = ? "
                "WHERE id = ?",
                (old_summary, old_lesson, old_active, old_failures, ep_id),
            )
            if self._fts:
                self._fts_replace(
                    ep_id,
                    (tool, sig, str(cur[0]), str(cur[1])),
                    (tool, sig, old_summary, old_lesson),
                )
            self._db.commit()

    def _fts_replace(
        self,
        ep_id: int,
        old: tuple[str, str, str, str],
        new: tuple[str, str, str, str] | None,
    ) -> None:
        self._db.execute(
            "INSERT INTO episodes_fts(episodes_fts, rowid, tool, error_signature, "
            "task_summary, lesson) VALUES ('delete', ?, ?, ?, ?, ?)",
            (ep_id, *old),
        )
        if new is not None:
            self._db.execute(
                "INSERT INTO episodes_fts(rowid, tool, error_signature, task_summary, lesson) "
                "VALUES (?, ?, ?, ?, ?)",
                (ep_id, *new),
            )

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": int(row[0]),
            "kind": str(row[1]),
            "tool": str(row[2]),
            "error_signature": str(row[3]),
            "task_summary": str(row[4]),
            "lesson": str(row[5]),
            "outcome": str(row[6]),
            "source": str(row[7]),
            "created": str(row[8]),
            "uses": int(row[9]),
            "failures": int(row[10]),
            "active": bool(row[11]),
        }
