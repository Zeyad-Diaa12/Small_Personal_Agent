"""Local persistence for watch definitions, check progress, and the proactive inbox."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, Unpack

from spa_core.shared.clock import utc_now

WatchKind = Literal["time", "folder", "page", "mcp", "spa"]
WatchLevel = Literal["off", "notice", "suggest", "act"]
WatchStatus = Literal["active", "paused", "proposed"]
ItemStatus = Literal["unread", "read", "snoozed", "dismissed", "opened"]


class WatchPatch(TypedDict, total=False):
    name: str
    kind: WatchKind
    target: dict[str, Any]
    predicate: dict[str, Any]
    interval_s: int
    level: WatchLevel
    status: WatchStatus
    instruction: str


class WatchStatePatch(TypedDict, total=False):
    cursor: Any
    last_fingerprint: str | None
    last_checked_at: str | None
    next_check_at: str | None
    last_matched_at: str | None
    last_notified_at: str | None
    consecutive_matches: int
    consecutive_dismissals: int
    paused_reason: str | None
    error_count: int


class NewItem(TypedDict):
    fingerprint: str
    title: str
    summary: str
    source_label: str
    urgency: NotRequired[str]
    evidence: NotRequired[dict[str, Any]]
    suggested_action: NotRequired[str]


_SCHEMA = """
    PRAGMA busy_timeout = 5000;
    PRAGMA journal_mode = WAL;
    PRAGMA synchronous = NORMAL;
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS watches (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('time','folder','page','mcp','spa')),
        target_json TEXT NOT NULL,
        predicate_json TEXT NOT NULL,
        interval_s INTEGER NOT NULL CHECK (interval_s > 0),
        level TEXT NOT NULL CHECK (level IN ('off','notice','suggest','act')),
        status TEXT NOT NULL CHECK (status IN ('active','paused','proposed')),
        instruction TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS watch_state (
        watch_id TEXT PRIMARY KEY REFERENCES watches(id) ON DELETE CASCADE,
        cursor_json TEXT NOT NULL DEFAULT 'null',
        last_fingerprint TEXT,
        last_checked_at TEXT,
        next_check_at TEXT,
        last_matched_at TEXT,
        last_notified_at TEXT,
        consecutive_matches INTEGER NOT NULL DEFAULT 0,
        consecutive_dismissals INTEGER NOT NULL DEFAULT 0,
        paused_reason TEXT,
        error_count INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS proactive_items (
        id TEXT PRIMARY KEY,
        watch_id TEXT NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
        watch_revision INTEGER NOT NULL,
        fingerprint TEXT NOT NULL,
        urgency TEXT NOT NULL,
        title TEXT NOT NULL,
        summary TEXT NOT NULL,
        evidence_json TEXT NOT NULL,
        source_label TEXT NOT NULL,
        suggested_action TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'unread'
            CHECK (status IN ('unread','read','snoozed','dismissed','opened')),
        snooze_until TEXT,
        chat_id TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (watch_id, watch_revision, fingerprint)
    );
    CREATE INDEX IF NOT EXISTS proactive_by_status ON proactive_items (status, created_at);
    CREATE TABLE IF NOT EXISTS routine_counts (
        tool_name TEXT NOT NULL,
        normalized_target TEXT NOT NULL,
        day_str TEXT NOT NULL,
        count INTEGER NOT NULL,
        proposed_at TEXT,
        PRIMARY KEY (tool_name, normalized_target, day_str)
    );
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        key.removesuffix("_json"): json.loads(value) if key.endswith("_json") else value
        for key, value in dict(row).items()
    }


def _timestamp(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Watch timestamps need a timezone.")
    return stamp.astimezone(UTC).isoformat(timespec="seconds")


class WatchStore:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create_watch(
        self, *, name: str, kind: WatchKind, target: dict[str, Any], predicate: dict[str, Any],
        interval_s: int, level: WatchLevel = "off", status: WatchStatus = "proposed",
        instruction: str = "",
    ) -> dict[str, Any]:  # fmt: skip
        watch_id, now = uuid.uuid4().hex, utc_now()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO watches (id, name, kind, target_json, predicate_json, interval_s,"
                " level, status, instruction, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    watch_id,
                    name,
                    kind,
                    _json(target),
                    _json(predicate),
                    interval_s,
                    level,
                    status,
                    instruction,
                    now,
                    now,
                ),
            )
            self._db.execute("INSERT INTO watch_state (watch_id) VALUES (?)", (watch_id,))
            return self._watch(watch_id)

    def _watch(self, watch_id: str) -> dict[str, Any]:
        row = self._db.execute("SELECT * FROM watches WHERE id = ?", (watch_id,)).fetchone()
        if row is None:
            raise KeyError(watch_id)
        return _row(row)

    def get_watch(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            try:
                return self._watch(watch_id)
            except KeyError:
                return None

    def list_watches(self, status: WatchStatus | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM watches WHERE (? IS NULL OR status = ?)"
                " ORDER BY updated_at DESC, id",
                (status, status),
            ).fetchall()
        return [_row(row) for row in rows]

    def update_watch(
        self, watch_id: str, *, expected_revision: int | None = None, **changes: Unpack[WatchPatch]
    ) -> dict[str, Any] | None:
        """Update a definition. Return None if it disappeared or its revision changed."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            current = self._db.execute("SELECT * FROM watches WHERE id = ?", (watch_id,)).fetchone()
            if current is None or (
                expected_revision is not None and current["revision"] != expected_revision
            ):
                return None
            watch = _row(current)
            fields = {
                key: changes.get(key)
                for key in WatchPatch.__annotations__
                if key in changes and watch[key] != changes.get(key)
            }
            json_fields = {"target", "predicate"}
            assignments: list[str] = []
            values: list[Any] = []
            for key, value in fields.items():
                column = f"{key}_json" if key in json_fields else key
                assignments.append(f"{column} = ?")
                values.append(_json(value) if key in json_fields else value)
            if not assignments:
                return watch
            reset = bool(fields.keys() & {"kind", "target", "predicate"})
            if reset or fields.keys() & {"level", "instruction", "interval_s", "status"}:
                assignments.append("revision = revision + 1")
            query = ", ".join([*assignments, "updated_at = ?"])
            self._db.execute(
                f"UPDATE watches SET {query} WHERE id = ?",  # noqa: S608 - fixed column names
                (*values, utc_now(), watch_id),
            )
            if reset:
                self._db.execute("DELETE FROM watch_state WHERE watch_id = ?", (watch_id,))
                self._db.execute("INSERT INTO watch_state (watch_id) VALUES (?)", (watch_id,))
            elif fields.keys() & {"interval_s", "status"}:
                self._db.execute(
                    "UPDATE watch_state SET next_check_at = NULL, paused_reason = NULL"
                    " WHERE watch_id = ?",
                    (watch_id,),
                )
            return self._watch(watch_id)

    def delete_watch(self, watch_id: str) -> bool:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM watches WHERE id = ?", (watch_id,)).rowcount > 0

    def get_state(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM watch_state WHERE watch_id = ?", (watch_id,)
            ).fetchone()
        return _row(row) if row is not None else None

    def _update_state(self, watch_id: str, state: WatchStatePatch) -> bool:
        assignments: list[str] = []
        values: list[Any] = []
        for key in WatchStatePatch.__annotations__:
            if key not in state:
                continue
            value = state.get(key)
            column = key
            if key == "cursor":
                column, value = "cursor_json", _json(value)
            elif key.endswith("_at") and value is not None:
                value = _timestamp(value)
            assignments.append(f"{column} = ?")
            values.append(value)
        if not assignments:
            return True
        query = ", ".join(assignments)
        return (
            self._db.execute(
                f"UPDATE watch_state SET {query} WHERE watch_id = ?",  # noqa: S608 - fixed columns
                (*values, watch_id),
            ).rowcount
            > 0
        )

    def update_state(self, watch_id: str, **state: Unpack[WatchStatePatch]) -> bool:
        with self._lock, self._db:
            return self._update_state(watch_id, state)

    def commit_check(
        self, watch_id: str, revision: int, *, state: WatchStatePatch, item: NewItem | None = None
    ) -> dict[str, Any] | None:
        """Atomically persist progress and an optional inbox item for the checked revision."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            watch = self._db.execute(
                "SELECT 1 FROM watches WHERE id = ? AND revision = ?"
                " AND status = 'active' AND level <> 'off'",
                (watch_id, revision),
            ).fetchone()
            if watch is None:
                return None
            if item is not None and "last_fingerprint" not in state:
                state = {**state, "last_fingerprint": item["fingerprint"]}
            self._update_state(watch_id, state)
            if item is None:
                return None
            row = self._db.execute(
                "INSERT INTO proactive_items (id, watch_id, watch_revision, fingerprint, urgency,"
                " title, summary, evidence_json, source_label, suggested_action, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(watch_id, watch_revision, fingerprint) DO NOTHING RETURNING *",
                (
                    uuid.uuid4().hex,
                    watch_id,
                    revision,
                    item["fingerprint"],
                    item.get("urgency", "normal"),
                    item["title"],
                    item["summary"],
                    _json(item.get("evidence", {})),
                    item["source_label"],
                    item.get("suggested_action", ""),
                    utc_now(),
                ),
            ).fetchone()
            return _row(row) if row is not None else None

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM proactive_items WHERE id = ?", (item_id,)
            ).fetchone()
        return _row(row) if row is not None else None

    def list_inbox(
        self, *, status: ItemStatus | None = None, watch_id: str | None = None, limit: int = 50,
        now: str | None = None,
    ) -> list[dict[str, Any]]:  # fmt: skip
        """List inbox items, returning expired snoozes to unread status."""
        now = _timestamp(now) if now is not None else utc_now()
        with self._lock, self._db:
            self._db.execute(
                "UPDATE proactive_items SET status = 'unread', snooze_until = NULL"
                " WHERE status = 'snoozed' AND snooze_until <= ?",
                (now,),
            )
            rows = self._db.execute(
                "SELECT * FROM proactive_items WHERE (? IS NULL OR watch_id = ?) AND"
                " (status = ? OR (? IS NULL AND status IN ('unread','read','opened')))"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (watch_id, watch_id, status, status, max(0, limit)),
            ).fetchall()
        return [_row(row) for row in rows]

    def unread_count(self, now: str | None = None) -> int:
        """Unread inbox items, counting snoozes that have ended as unread again."""
        now = _timestamp(now) if now is not None else utc_now()
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM proactive_items WHERE status = 'unread'"
                " OR (status = 'snoozed' AND snooze_until <= ?)",
                (now,),
            ).fetchone()
        return int(row[0])

    def snooze(self, item_id: str, until: str) -> bool:
        with self._lock, self._db:
            return (
                self._db.execute(
                    "UPDATE proactive_items SET status = 'snoozed', snooze_until = ? WHERE id = ?"
                    " AND status IN ('unread','read','snoozed')",
                    (_timestamp(until), item_id),
                ).rowcount
                > 0
            )

    def mark_read(self, item_id: str) -> bool:
        with self._lock, self._db:
            return (
                self._db.execute(
                    "UPDATE proactive_items SET status = 'read' WHERE id = ? AND status = 'unread'",
                    (item_id,),
                ).rowcount
                > 0
            )

    def dismiss(self, item_id: str) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "UPDATE proactive_items SET status = 'dismissed', snooze_until = NULL WHERE id = ?"
                " AND status <> 'dismissed' RETURNING watch_id",
                (item_id,),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE watch_state SET consecutive_dismissals = consecutive_dismissals + 1"
                " WHERE watch_id = ?",
                (row["watch_id"],),
            )
            return True

    def mark_opened(self, item_id: str, chat_id: str) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "UPDATE proactive_items SET status = 'opened', chat_id = ?, snooze_until = NULL"
                " WHERE id = ? AND status IN ('unread','read','snoozed') RETURNING watch_id",
                (chat_id, item_id),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE watch_state SET consecutive_dismissals = 0 WHERE watch_id = ?",
                (row["watch_id"],),
            )
            return True

    def record_routine_use(
        self, tool_name: str, normalized_target: str, day_str: str | None = None
    ) -> bool:
        """Return True once, at three uses across at least two different local dates."""
        day = date.fromisoformat(day_str) if day_str is not None else date.today()
        day_str = day.isoformat()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO routine_counts (tool_name, normalized_target, day_str, count)"
                " VALUES (?, ?, ?, 1) ON CONFLICT(tool_name, normalized_target, day_str)"
                " DO UPDATE SET count = count + 1",
                (tool_name, normalized_target, day_str),
            )
            count, days, proposed = self._db.execute(
                "SELECT SUM(count), COUNT(*), MAX(proposed_at) FROM routine_counts"
                " WHERE tool_name = ? AND normalized_target = ?",
                (tool_name, normalized_target),
            ).fetchone()
            if count < 3 or days < 2 or proposed is not None:
                return False
            self._db.execute(
                "UPDATE routine_counts SET proposed_at = ? WHERE tool_name = ?"
                " AND normalized_target = ? AND day_str = ?",
                (utc_now(), tool_name, normalized_target, day_str),
            )
            return True
