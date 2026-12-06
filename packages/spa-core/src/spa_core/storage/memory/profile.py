"""User profile ("About you") store (ADR-0036 §1)."""

from __future__ import annotations

import sqlite3
import threading

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import FIELDS, PROFILE, MemoryRefused, check_text
from spa_core.storage.memory.undo import UndoStack


class ProfileStore:
    """Reads and updates named user profile fields in the ``profile`` table."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock, undo: UndoStack) -> None:
        self._db = db
        self._lock = lock
        self._undo = undo

    def get(self) -> dict[str, str]:
        with self._lock:
            rows = dict(self._db.execute("SELECT key, value FROM profile").fetchall())
        return {f.key: rows.get(f.key, "") for f in PROFILE}

    def set(self, key: str, value: str, *, by_agent: bool = False) -> str:
        spec = FIELDS.get(key)
        if spec is None:
            raise MemoryRefused(f"There is no profile field named {key!r}.")
        if by_agent and not spec.agent:
            raise MemoryRefused(f"Only the user can change {spec.label!r}, in Settings.")
        value = check_text(value, spec.limit, one_line=spec.agent)
        if spec.choices and value:
            match = next((c for c in spec.choices if c == value.casefold()), None)
            if match is None:
                raise MemoryRefused(f"{spec.label} can be {' or '.join(spec.choices)}.")
            value = match
        previous = self._write(key, value)
        if by_agent:
            self._undo.record(
                "profile",
                field=key,
                label=spec.label,
                text=value,
                previous=previous,
                undo=lambda: self._write(key, previous),
            )
        else:
            self._undo.notify({"action": "profile", "field": key})
        return value

    def _write(self, key: str, value: str) -> str:
        with self._lock:
            row = self._db.execute("SELECT value FROM profile WHERE key = ?", (key,)).fetchone()
            if value:
                self._db.execute(
                    "INSERT INTO profile (key, value, updated) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated = excluded.updated",
                    (key, value, utc_now()),
                )
            else:
                self._db.execute("DELETE FROM profile WHERE key = ?", (key,))
            self._db.commit()
        return row[0] if row else ""
