"""Episodic error-fix and task-lesson store in ``memory.db`` (ADR-0046, ADR-0047)."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from functools import partial
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import (
    EPISODES_PROMPT_CHARS,
    GENERIC_TASK_STEMS,
    MAX_ACTIVE_EPISODES,
    MAX_EPISODES_RECALL,
    check_episode_text,
    check_text,
    fts_query,
    meaningful_tokens,
)
from spa_core.storage.memory.undo import UndoStack
from spa_core.storage.redact import scrub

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
        error_signature, task_summary = scrub(error_signature), scrub(task_summary)
        lesson = scrub(lesson)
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
                undo: Callable[[], Any] = partial(
                    self._restore_fix,
                    ep_id,
                    tool_clean,
                    sig_clean,
                    old_summary,
                    old_lesson,
                    old_active,
                    old_failures,
                )
            else:
                ep_id = self._insert_fix(tool_clean, sig_clean, summary_clean, lesson_clean, source)
                undo = partial(self.delete, ep_id)
        # Outside the lock: the undo stack takes the same lock to keep the change.
        self._undo.record(
            "episode_saved",
            episode_id=ep_id,
            text=lesson_clean,
            tool=tool_clean,
            kind="error_fix",
            learned=True,
            undo=undo,
        )
        return ep_id

    def _insert_fix(self, tool: str, sig: str, summary: str, lesson: str, source: str) -> int:
        """Insert a new error fix; the caller holds the lock."""
        cur = self._db.execute(
            "INSERT INTO episodes "
            "(kind, tool, error_signature, task_summary, lesson, outcome, source, created, "
            "uses, failures, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 1)",
            ("error_fix", tool, sig, summary, lesson, "fixed", source, utc_now()),
        )
        ep_id = int(cur.lastrowid or 0)
        if self._fts:
            self._db.execute(
                "INSERT INTO episodes_fts(rowid, tool, error_signature, task_summary, lesson) "
                "VALUES (?, ?, ?, ?, ?)",
                (ep_id, tool, sig, summary, lesson),
            )
        self._prune_active_locked()
        self._db.commit()
        return ep_id

    def find_similar_lesson(self, lesson: str, *, tool: str = "") -> dict[str, Any] | None:
        """Return an active ``lesson`` episode that already says essentially the same thing."""
        clean = " ".join((lesson or "").split())
        if not clean:
            return None
        target_tokens = meaningful_tokens(clean)
        tool_norm = (tool or "").strip().casefold()
        for ep in self.list(active_only=True):
            if ep["kind"] != "lesson":
                continue
            existing = str(ep["lesson"])
            if existing.casefold() == clean.casefold():
                return ep
            ep_tokens = meaningful_tokens(existing)
            if not target_tokens or not ep_tokens:
                continue
            shared = len(target_tokens & ep_tokens)
            if shared < 2:
                continue
            jaccard = shared / len(target_tokens | ep_tokens)
            containment = shared / min(len(target_tokens), len(ep_tokens))
            same_tool = bool(tool_norm) and str(ep["tool"]).strip().casefold() == tool_norm
            if jaccard >= 0.65 or (same_tool and (jaccard >= 0.50 or containment >= 0.80)):
                return ep
        return None

    def has_covering_lesson(self, instruction: str, tools: set[str]) -> bool:
        """True when active learned ``lesson`` episode(s) already cover this task's specific
        intent and substantive tools, so SPA does not waste tokens re-learning a repeated task."""
        if not tools:
            return False
        inst_tokens = meaningful_tokens(instruction)
        inst_specific = inst_tokens - GENERIC_TASK_STEMS
        if not inst_tokens or not inst_specific:
            return False
        active_lessons = [ep for ep in self.list(active_only=True) if ep["kind"] == "lesson"]
        if not active_lessons:
            return False
        matching: list[dict[str, Any]] = []
        covered_tools: set[str] = set()
        for ep in active_lessons:
            ep_text = f"{ep['task_summary']} {ep['lesson']}"
            ep_tokens = meaningful_tokens(ep_text)
            if not ep_tokens:
                continue
            shared = len(inst_tokens & ep_tokens)
            specific_shared = len(inst_specific & ep_tokens)
            overlap = shared / len(inst_tokens)
            if specific_shared >= 1 and shared >= 2 and overlap >= 0.50:
                matching.append(ep)
                if ep["tool"]:
                    covered_tools.add(str(ep["tool"]))
                lowered = ep_text.casefold()
                for t in tools:
                    if t.casefold() in lowered:
                        covered_tools.add(t)
        return bool(matching) and tools <= covered_tools

    def save_lesson(
        self,
        *,
        task_summary: str,
        lesson: str,
        tool: str = "",
        source: str = "learned",
    ) -> int:
        """Save a concise cross-chat workflow lesson (deduplicated against exact and near
        duplicates)."""
        task_summary, lesson = scrub(task_summary), scrub(lesson)
        tool_clean = check_text(tool, 80) if tool else ""
        summary_clean = check_text(task_summary, 200)
        lesson_clean = check_episode_text(lesson, kind="lesson")
        existing = self.find_similar_lesson(lesson_clean, tool=tool_clean)
        if existing is not None:
            return int(existing["id"])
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
            self._prune_active_locked()
            self._db.commit()
        self._undo.record(
            "episode_saved",
            episode_id=ep_id,
            text=lesson_clean,
            tool=tool_clean,
            kind="lesson",
            learned=True,
            undo=lambda: self.delete(ep_id),
        )
        return ep_id

    def find_fix(
        self, tool: str, error_signature: str, error_text: str = ""
    ) -> dict[str, Any] | None:
        """Find the best active error fix: exact ``(tool, error_signature)`` first, then FTS5."""
        error_signature = scrub(error_signature)  # as it was saved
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
        record_use: bool = True,
    ) -> list[dict[str, Any]]:
        """Retrieve up to ``limit`` genuinely relevant active lessons matching ``instruction``.

        Applies a specificity relevance gate so generic verbs alone (e.g. "open" or "send")
        never pull unrelated lessons into context.
        """
        inst_tokens = meaningful_tokens(instruction)
        inst_specific = inst_tokens - GENERIC_TASK_STEMS
        if not inst_tokens or not inst_specific:
            return []
        active = self.list(active_only=True)
        if not active:
            return []
        by_id = {ep["id"]: ep for ep in active}
        fts_rank: dict[int, int] = {}
        terms = fts_query(instruction)
        if self._fts and terms is not None:
            try:
                with self._lock:
                    rows = self._db.execute(
                        "SELECT rowid FROM episodes_fts WHERE episodes_fts MATCH ? "
                        "ORDER BY bm25(episodes_fts) LIMIT ?",
                        (terms, limit * 5),
                    ).fetchall()
                fts_rank = {int(r[0]): idx for idx, r in enumerate(rows) if int(r[0]) in by_id}
            except sqlite3.OperationalError:
                fts_rank = {}

        scored: list[tuple[tuple[int, int, int, int, int], dict[str, Any]]] = []
        for ep in active:
            ep_tokens = meaningful_tokens(f"{ep['tool']} {ep['task_summary']} {ep['lesson']}")
            if not ep_tokens:
                continue
            total_shared = len(inst_tokens & ep_tokens)
            specific_shared = len(inst_specific & ep_tokens)
            # Precision gate: require real subject overlap, never a lone generic verb.
            relevant = specific_shared >= 2 or (
                specific_shared >= 1 and (total_shared >= 2 or len(inst_specific) == 1)
            )
            if not relevant:
                continue
            proven = 1 if ep["uses"] > 0 and ep["failures"] == 0 else 0
            fts_bonus = 1 if ep["id"] in fts_rank else 0
            rank_key = (
                specific_shared * 3 + total_shared,
                fts_bonus,
                proven,
                -int(ep["failures"]),
                int(ep["id"]),
            )
            scored.append((rank_key, ep))

        scored.sort(key=lambda item: item[0], reverse=True)
        picked: list[dict[str, Any]] = []
        total = 0
        for _, ep in scored:
            line = ep["lesson"]
            if total + len(line) + 4 > max_chars and picked:
                break
            if len(line) > max_chars:
                continue
            picked.append(ep)
            total += len(line) + 4
            if len(picked) >= limit:
                break
        if picked and record_use:
            with self._lock:
                for ep in picked:
                    self._db.execute(
                        "UPDATE episodes SET uses = uses + 1 WHERE id = ?", (ep["id"],)
                    )
                self._db.commit()
        return picked

    def _prune_active_locked(self) -> None:
        """Archive oldest least-used active episodes beyond ``MAX_ACTIVE_EPISODES``; caller
        holds the lock."""
        rows = self._db.execute(
            "SELECT id FROM episodes WHERE active = 1 ORDER BY uses DESC, id DESC"
        ).fetchall()
        if len(rows) <= MAX_ACTIVE_EPISODES:
            return
        to_archive = [(int(r[0]),) for r in rows[MAX_ACTIVE_EPISODES:]]
        self._db.executemany("UPDATE episodes SET active = 0 WHERE id = ?", to_archive)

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
