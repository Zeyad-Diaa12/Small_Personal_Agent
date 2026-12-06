"""Default apps and websites per kind of task (ADR-0044)."""

from __future__ import annotations

import re
import sqlite3
import threading

from spa_core.shared.clock import utc_now
from spa_core.storage.memory.schema import (
    APP_CHARS,
    BROWSER_NAMES,
    BROWSERS,
    MAX_DEFAULTS,
    TASK_CHARS,
    URL_CHARS,
    MemoryRefused,
    check_text,
    describe_default,
)
from spa_core.storage.memory.undo import UndoStack


class DefaultAppStore:
    """Stores task-to-app/website defaults in the ``defaults`` table."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock, undo: UndoStack) -> None:
        self._db = db
        self._lock = lock
        self._undo = undo

    def list(self) -> list[dict[str, str]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT task, app, url, browser FROM defaults ORDER BY key"
            ).fetchall()
        return [{"task": r[0], "app": r[1], "url": r[2], "browser": r[3]} for r in rows]

    def set(
        self, task: str, *, app: str = "", url: str = "", browser: str = "", by_agent: bool = False
    ) -> dict[str, str]:
        task = check_text(task, TASK_CHARS)
        app = check_text(app, APP_CHARS)
        url = url.strip()
        if not task:
            raise MemoryRefused("Name the task, such as Music or Email.")
        if bool(app) == bool(url):
            raise MemoryRefused("Give either an app or a website address, not both.")
        if url:
            if len(url) > URL_CHARS or any(c.isspace() for c in url):
                raise MemoryRefused(f"Use a web address of at most {URL_CHARS} characters.")
            if not re.match(r"(?i)https?://[^/?#]+", url):
                raise MemoryRefused("A website needs an http:// or https:// address.")
            check_text(url, URL_CHARS)
        wanted = " ".join(browser.lower().split())
        if wanted and app:
            raise MemoryRefused("A browser can only be set for a website.")
        if wanted and wanted not in BROWSER_NAMES:
            raise MemoryRefused(f"The browser can be {', '.join(BROWSERS.values())}.")
        entry = {"task": task, "app": app, "url": url, "browser": BROWSER_NAMES.get(wanted, "")}
        key = task.casefold()
        with self._lock:
            count = self._db.execute("SELECT COUNT(*) FROM defaults").fetchone()[0]
            exists = self._db.execute("SELECT 1 FROM defaults WHERE key = ?", (key,)).fetchone()
        if not exists and count >= MAX_DEFAULTS:
            raise MemoryRefused(f"There can be at most {MAX_DEFAULTS} default apps.")
        previous = self._write(key, entry)
        if by_agent:
            self._undo.record(
                "default",
                task=task,
                text=describe_default(entry),
                undo=lambda: self._write(key, previous),
            )
        else:
            self._undo.notify({"action": "default", "task": task})
        return entry

    def delete(self, task: str) -> bool:
        if self._write(" ".join(task.split()).casefold(), None) is None:
            return False
        self._undo.notify({"action": "default", "task": task})
        return True

    def _write(self, key: str, entry: dict[str, str] | None) -> dict[str, str] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT task, app, url, browser FROM defaults WHERE key = ?", (key,)
            ).fetchone()
            if entry:
                self._db.execute(
                    "INSERT INTO defaults (key, task, app, url, browser, updated) "
                    "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
                    "task = excluded.task, app = excluded.app, url = excluded.url, "
                    "browser = excluded.browser, updated = excluded.updated",
                    (key, entry["task"], entry["app"], entry["url"], entry["browser"], utc_now()),
                )
            else:
                self._db.execute("DELETE FROM defaults WHERE key = ?", (key,))
            self._db.commit()
        return dict(zip(("task", "app", "url", "browser"), row, strict=True)) if row else None
