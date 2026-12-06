"""Saved user facts store with SQLite FTS5 ranking (ADR-0036 §2)."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import (
    ALL_FACTS_CHARS,
    FACT_CHARS,
    FACTS_RANKED,
    MemoryRefused,
    check_text,
    fts_query,
)
from spa_core.storage.memory.undo import UndoStack


class FactStore:
    """CRUD and FTS5 retrieval for short facts in the ``notes`` table."""

    def __init__(
        self, db: sqlite3.Connection, lock: threading.Lock, fts: bool, undo: UndoStack
    ) -> None:
        self._db = db
        self._lock = lock
        self._fts = fts
        self._undo = undo

    def remember(self, text: str, *, source: str = "chat") -> int:
        text = check_text(text, FACT_CHARS)
        if not text:
            raise MemoryRefused("Nothing to remember.")
        with self._lock:
            same = self._db.execute(
                "SELECT id FROM notes WHERE lower(text) = lower(?)", (text,)
            ).fetchone()
            if same:
                return int(same[0])
            cur = self._db.execute(
                "INSERT INTO notes (text, created, source) VALUES (?, ?, ?)",
                (text, utc_now(), source),
            )
            note_id = int(cur.lastrowid or 0)
            if self._fts:
                self._db.execute(
                    "INSERT INTO notes_fts(rowid, text) VALUES (?, ?)", (note_id, text)
                )
            self._db.commit()
        if source == "chat":
            self._undo.record(
                "saved", note_id=note_id, text=text, undo=lambda: self.delete(note_id)
            )
        else:
            self._undo.notify({"action": "added", "id": note_id})
        return note_id

    def update(self, note_id: int, text: str) -> bool:
        text = check_text(text, FACT_CHARS)
        if not text:
            raise MemoryRefused("A fact can't be empty; delete it instead.")
        with self._lock:
            old = self._get(note_id)
            if old is None:
                return False
            self._db.execute("UPDATE notes SET text = ? WHERE id = ?", (text, note_id))
            if self._fts:
                self._fts_replace(note_id, old["text"], text)
            self._db.commit()
        self._undo.notify({"action": "edited", "id": note_id})
        return True

    def delete(self, note_id: int) -> dict[str, Any] | None:
        with self._lock:
            old = self._get(note_id)
            if old is None:
                return None
            self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            if self._fts:
                self._fts_replace(note_id, old["text"], None)
            self._db.commit()
        return old

    def forget(self, note_id: int) -> dict[str, Any] | None:
        old = self.delete(note_id)
        if old is not None:
            self._undo.record(
                "forgot", note_id=note_id, text=old["text"], undo=lambda: self._restore(old)
            )
        return old

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, text, created, source FROM notes ORDER BY id DESC"
            ).fetchall()
        return [{"id": r[0], "text": r[1], "created": r[2], "source": r[3]} for r in rows]

    def search(self, query: str, limit: int = FACTS_RANKED) -> list[dict[str, Any]]:
        terms = fts_query(query)
        if terms is None:
            return self.all()[:limit]
        if self._fts:
            try:
                with self._lock:
                    ids = [
                        r[0]
                        for r in self._db.execute(
                            "SELECT rowid FROM notes_fts WHERE notes_fts MATCH ? "
                            "ORDER BY bm25(notes_fts) LIMIT ?",
                            (terms, limit),
                        )
                    ]
                by_id = {n["id"]: n for n in self.all()}
                return [by_id[i] for i in ids if i in by_id]
            except sqlite3.OperationalError:
                pass
        words = [w.strip('"') for w in terms.split(" OR ")]
        scored = [(sum(w in n["text"].casefold() for w in words), n) for n in self.all()]
        return [n for s, n in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]

    def for_task(self, instruction: str) -> list[dict[str, Any]]:
        notes = self.all()
        if sum(len(n["text"]) + 3 for n in notes) <= ALL_FACTS_CHARS:
            return notes
        return self.search(instruction)

    def _get(self, note_id: int) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT id, text, created, source FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        return {"id": row[0], "text": row[1], "created": row[2], "source": row[3]} if row else None

    def _fts_replace(self, note_id: int, old: str, new: str | None) -> None:
        self._db.execute(
            "INSERT INTO notes_fts(notes_fts, rowid, text) VALUES ('delete', ?, ?)",
            (note_id, old),
        )
        if new is not None:
            self._db.execute("INSERT INTO notes_fts(rowid, text) VALUES (?, ?)", (note_id, new))

    def _restore(self, note: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO notes (id, text, created, source) VALUES (?, ?, ?, ?)",
                (note["id"], note["text"], note["created"], note["source"]),
            )
            if self._fts:
                self._db.execute(
                    "INSERT INTO notes_fts(rowid, text) VALUES (?, ?)", (note["id"], note["text"])
                )
            self._db.commit()
