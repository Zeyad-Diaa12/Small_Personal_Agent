"""Staged learning suggestions awaiting explicit user approval (ADR-0047 §6)."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import MAX_SUGGESTIONS
from spa_core.storage.redact import scrub, scrub_value


class SuggestionStore:
    """Persists staged memory patches and error-fix suggestions when tainted or in suggest mode."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock) -> None:
        self._db = db
        self._lock = lock

    def add(
        self,
        *,
        kind: str,
        summary: str,
        payload: dict[str, Any],
        tainted: bool,
    ) -> dict[str, Any]:
        suggestion_id = uuid.uuid4().hex[:12]
        now = utc_now()
        summary, payload = scrub(summary), scrub_value(payload)
        encoded = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            self._db.execute(
                "INSERT INTO learning_suggestions "
                "(id, kind, summary, payload_json, tainted, created) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (suggestion_id, kind, summary[:240], encoded, 1 if tainted else 0, now),
            )
            # Keep at most MAX_SUGGESTIONS newest entries.
            self._db.execute(
                "DELETE FROM learning_suggestions WHERE id NOT IN ("
                "SELECT id FROM learning_suggestions ORDER BY created DESC LIMIT ?)",
                (MAX_SUGGESTIONS,),
            )
            self._db.commit()
        return {
            "id": suggestion_id,
            "kind": kind,
            "summary": summary[:240],
            "payload": payload,
            "tainted": tainted,
            "created": now,
        }

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, kind, summary, payload_json, tainted, created "
                "FROM learning_suggestions ORDER BY created DESC"
            ).fetchall()
        return [self._row(r) for r in rows]

    def get(self, suggestion_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, kind, summary, payload_json, tainted, created "
                "FROM learning_suggestions WHERE id = ?",
                (suggestion_id,),
            ).fetchone()
        return self._row(row) if row else None

    def delete(self, suggestion_id: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM learning_suggestions WHERE id = ?", (suggestion_id,)
            )
            self._db.commit()
        return cur.rowcount > 0

    def clear(self) -> None:
        self._db.execute("DELETE FROM learning_suggestions")

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        try:
            payload = json.loads(str(row[3]))
        except ValueError:
            payload = {}
        return {
            "id": str(row[0]),
            "kind": str(row[1]),
            "summary": str(row[2]),
            "payload": payload if isinstance(payload, dict) else {},
            "tainted": bool(row[4]),
            "created": str(row[5]),
        }
