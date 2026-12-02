"""A first, simple memory (ADR-0018): notes in local SQLite that the user can see and delete.

Only what the user asked to remember is stored. Text that looks like a secret is refused
(ADR-0018: secrets are never stored). Vector search comes later.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SECRET = re.compile(
    r"(?i)(password|passwort|passcode|\bpin\b|api[_ -]?key|secret|token|private key|"
    r"-----BEGIN|\b(?:\d[ -]?){13,19}\b|\biban\b)"
)


class MemoryRefused(ValueError):
    pass


class Memory:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS notes ("
            "id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT NOT NULL)"
        )
        self._db.commit()

    def remember(self, text: str) -> int:
        text = text.strip()
        if not text:
            raise MemoryRefused("Nothing to remember.")
        if _SECRET.search(text):
            raise MemoryRefused(
                "This looks like a password, key or card number; SPA never stores secrets."
            )
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO notes (text, created) VALUES (?, ?)",
                (text, datetime.now(UTC).isoformat(timespec="seconds")),
            )
            self._db.commit()
            return int(cur.lastrowid or 0)

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        words = [w for w in re.findall(r"\w+", query.casefold()) if len(w) > 2]
        notes = self.all()
        if not words:
            return notes[:limit]
        scored = [(sum(w in n["text"].casefold() for w in words), n) for n in notes]
        return [n for s, n in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, text, created FROM notes ORDER BY id DESC"
            ).fetchall()
        return [{"id": r[0], "text": r[1], "created": r[2]} for r in rows]

    def delete(self, note_id: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            self._db.commit()
            return cur.rowcount > 0

    def close(self) -> None:
        self._db.close()
