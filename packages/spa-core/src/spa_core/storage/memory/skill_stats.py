"""Local per-skill quality stats in ``memory.db`` (ADR-0048 §5)."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from spa_core.shared.clock import utc_now


class SkillStatsStore:
    """Tracks local uses, successes, and failures per skill to surface brittle skills."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock) -> None:
        self._db = db
        self._lock = lock

    def record(self, skill_name: str, *, succeeded: bool, error: str = "") -> None:
        name = skill_name.strip()
        if not name:
            return
        now = utc_now()
        err = " ".join(error.split())[:200]
        with self._lock:
            row = self._db.execute(
                "SELECT uses, successes, failures, recent_failures FROM skill_stats "
                "WHERE skill_name = ?",
                (name,),
            ).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO skill_stats "
                    "(skill_name, uses, successes, failures, recent_failures, last_used, "
                    "last_error) VALUES (?, 1, ?, ?, ?, ?, ?)",
                    (
                        name,
                        1 if succeeded else 0,
                        0 if succeeded else 1,
                        0 if succeeded else 1,
                        now,
                        "" if succeeded else err,
                    ),
                )
            else:
                uses = int(row[0]) + 1
                successes = int(row[1]) + (1 if succeeded else 0)
                failures = int(row[2]) + (0 if succeeded else 1)
                recent = 0 if succeeded else int(row[3]) + 1
                self._db.execute(
                    "UPDATE skill_stats SET uses = ?, successes = ?, failures = ?, "
                    "recent_failures = ?, last_used = ?, last_error = ? WHERE skill_name = ?",
                    (uses, successes, failures, recent, now, "" if succeeded else err, name),
                )
            self._db.commit()

    def get(self, skill_name: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT skill_name, uses, successes, failures, recent_failures, last_used, "
                "last_error FROM skill_stats WHERE skill_name = ?",
                (skill_name,),
            ).fetchone()
        return self._row(row) if row else None

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT skill_name, uses, successes, failures, recent_failures, last_used, "
                "last_error FROM skill_stats ORDER BY last_used DESC"
            ).fetchall()
        return [self._row(r) for r in rows]

    def clear(self) -> None:
        self._db.execute("DELETE FROM skill_stats")

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        return {
            "skill_name": str(row[0]),
            "uses": int(row[1]),
            "successes": int(row[2]),
            "failures": int(row[3]),
            "recent_failures": int(row[4]),
            "last_used": str(row[5]),
            "last_error": str(row[6]),
            "needs_review": int(row[4]) >= 2,
        }
