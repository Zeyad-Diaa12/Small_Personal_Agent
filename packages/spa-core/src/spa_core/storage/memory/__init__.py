"""Memory facade (ADR-0018, ADR-0036, ADR-0044): profile, saved facts, and default apps."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.storage.memory.defaults import DefaultAppStore
from spa_core.storage.memory.episodes import EpisodeStore
from spa_core.storage.memory.facts import FactStore
from spa_core.storage.memory.profile import ProfileStore
from spa_core.storage.memory.schema import (
    AGENT_FIELDS as AGENT_FIELDS,
)
from spa_core.storage.memory.schema import (
    ALL_FACTS_CHARS as ALL_FACTS_CHARS,
)
from spa_core.storage.memory.schema import (
    APP_CHARS as APP_CHARS,
)
from spa_core.storage.memory.schema import (
    BROWSERS as BROWSERS,
)
from spa_core.storage.memory.schema import (
    EPISODE_CHARS as EPISODE_CHARS,
)
from spa_core.storage.memory.schema import (
    EPISODES_PROMPT_CHARS as EPISODES_PROMPT_CHARS,
)
from spa_core.storage.memory.schema import (
    FACT_CATEGORIES as FACT_CATEGORIES,
)
from spa_core.storage.memory.schema import (
    FACT_CHARS as FACT_CHARS,
)
from spa_core.storage.memory.schema import (
    FACTS_RANKED as FACTS_RANKED,
)
from spa_core.storage.memory.schema import (
    FIELDS as FIELDS,
)
from spa_core.storage.memory.schema import (
    MAX_DEFAULTS as MAX_DEFAULTS,
)
from spa_core.storage.memory.schema import (
    MAX_EPISODES_RECALL as MAX_EPISODES_RECALL,
)
from spa_core.storage.memory.schema import (
    PROFILE as PROFILE,
)
from spa_core.storage.memory.schema import (
    STARTER_TASKS as STARTER_TASKS,
)
from spa_core.storage.memory.schema import (
    TASK_CHARS as TASK_CHARS,
)
from spa_core.storage.memory.schema import (
    UNDO_KEPT as UNDO_KEPT,
)
from spa_core.storage.memory.schema import (
    URL_CHARS as URL_CHARS,
)
from spa_core.storage.memory.schema import (
    Field as Field,
)
from spa_core.storage.memory.schema import (
    MemoryRefused as MemoryRefused,
)
from spa_core.storage.memory.schema import (
    check_category as check_category,
)
from spa_core.storage.memory.schema import (
    check_episode_text as check_episode_text,
)
from spa_core.storage.memory.schema import (
    check_text as check_text,
)
from spa_core.storage.memory.schema import (
    describe_default as describe_default,
)
from spa_core.storage.memory.schema import (
    has_unsafe_fix_pattern as has_unsafe_fix_pattern,
)
from spa_core.storage.memory.skill_stats import SkillStatsStore
from spa_core.storage.memory.suggestions import SuggestionStore
from spa_core.storage.memory.undo import UndoStack


class Memory:
    """Facade over local SQLite stores for facts, user profile, default apps, and undo."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            "PRAGMA busy_timeout = 5000;PRAGMA journal_mode = WAL;PRAGMA synchronous = NORMAL;"
        )
        self._db.executescript(
            "CREATE TABLE IF NOT EXISTS notes ("
            " id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS profile ("
            " key TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS defaults ("
            " key TEXT PRIMARY KEY, task TEXT NOT NULL, app TEXT NOT NULL, url TEXT NOT NULL,"
            " browser TEXT NOT NULL, updated TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS episodes ("
            " id INTEGER PRIMARY KEY, kind TEXT NOT NULL, tool TEXT NOT NULL,"
            " error_signature TEXT NOT NULL, task_summary TEXT NOT NULL, lesson TEXT NOT NULL,"
            " outcome TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL,"
            " uses INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,"
            " active INTEGER NOT NULL DEFAULT 1);"
            "CREATE TABLE IF NOT EXISTS skill_stats ("
            " skill_name TEXT PRIMARY KEY, uses INTEGER NOT NULL DEFAULT 0,"
            " successes INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,"
            " recent_failures INTEGER NOT NULL DEFAULT 0, last_used TEXT NOT NULL DEFAULT '',"
            " last_error TEXT NOT NULL DEFAULT '');"
            "CREATE TABLE IF NOT EXISTS learning_suggestions ("
            " id TEXT PRIMARY KEY, kind TEXT NOT NULL, summary TEXT NOT NULL,"
            " payload_json TEXT NOT NULL, tainted INTEGER NOT NULL DEFAULT 0,"
            " created TEXT NOT NULL);"
        )
        columns = {r[1] for r in self._db.execute("PRAGMA table_info(notes)")}
        if "source" not in columns:
            self._db.execute("ALTER TABLE notes ADD COLUMN source TEXT NOT NULL DEFAULT 'chat'")
        if "category" not in columns:
            self._db.execute("ALTER TABLE notes ADD COLUMN category TEXT NOT NULL DEFAULT 'fact'")
        if "uses" not in columns:
            self._db.execute("ALTER TABLE notes ADD COLUMN uses INTEGER NOT NULL DEFAULT 0")
        if "last_used" not in columns:
            self._db.execute("ALTER TABLE notes ADD COLUMN last_used TEXT NOT NULL DEFAULT ''")
        self._fts = self._open_fts()
        self._db.commit()

        self._undo_stack = UndoStack(self._lock)
        self.facts = FactStore(self._db, self._lock, self._fts, self._undo_stack)
        self.profiles = ProfileStore(self._db, self._lock, self._undo_stack)
        self.default_apps = DefaultAppStore(self._db, self._lock, self._undo_stack)
        self.episodes = EpisodeStore(self._db, self._lock, self._fts, self._undo_stack)
        self.skill_stats = SkillStatsStore(self._db, self._lock)
        self.suggestions = SuggestionStore(self._db, self._lock)

    @property
    def listener(self) -> Callable[[dict[str, Any]], None]:
        return self._undo_stack.listener

    @listener.setter
    def listener(self, fn: Callable[[dict[str, Any]], None]) -> None:
        self._undo_stack.listener = fn

    def _open_fts(self) -> bool:
        try:
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5("
                "text, content='notes', content_rowid='id', "
                "tokenize='unicode61 remove_diacritics 2')"
            )
            self._db.execute("INSERT INTO notes_fts(notes_fts) VALUES ('rebuild')")
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5("
                "tool, error_signature, task_summary, lesson, content='episodes', "
                "content_rowid='id', tokenize='unicode61 remove_diacritics 2')"
            )
            self._db.execute("INSERT INTO episodes_fts(episodes_fts) VALUES ('rebuild')")
            return True
        except sqlite3.OperationalError:
            return False

    # ---- facts ------------------------------------------------------------------------------
    def remember(self, text: str, *, source: str = "chat", category: str = "fact") -> int:
        return self.facts.remember(text, source=source, category=category)

    def update(self, note_id: int, text: str, *, category: str | None = None) -> bool:
        return self.facts.update(note_id, text, category=category)

    def patch_fact(
        self,
        op: str,
        text: str,
        *,
        target_id: int | None = None,
        category: str = "fact",
        source: str = "learned",
    ) -> int:
        return self.facts.patch(op, text, target_id=target_id, category=category, source=source)

    def fact_source(self, note_id: int) -> str | None:
        """Who saved a fact (``chat``, ``you``, ``learned``, …); ``None`` if there is none."""
        return self.facts.source(note_id)

    def delete(self, note_id: int) -> dict[str, Any] | None:
        return self.facts.delete(note_id)

    def forget(self, note_id: int) -> dict[str, Any] | None:
        return self.facts.forget(note_id)

    def all(self) -> list[dict[str, Any]]:
        return self.facts.all()

    def search(self, query: str, limit: int = FACTS_RANKED) -> list[dict[str, Any]]:
        return self.facts.search(query, limit=limit)

    def for_task(self, instruction: str) -> list[dict[str, Any]]:
        return self.facts.for_task(instruction)

    def forget_everything(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM notes")
            self._db.execute("DELETE FROM profile")
            self._db.execute("DELETE FROM defaults")
            self.episodes.clear()
            self.skill_stats.clear()
            self.suggestions.clear()
            if self._fts:
                self._db.execute("INSERT INTO notes_fts(notes_fts) VALUES ('rebuild')")
            self._db.commit()
            self._undo_stack.clear()
        self._undo_stack.notify({"action": "cleared"})

    # ---- profile ----------------------------------------------------------------------------
    def profile(self) -> dict[str, str]:
        return self.profiles.get()

    def set_profile(self, key: str, value: str, *, by_agent: bool = False) -> str:
        return self.profiles.set(key, value, by_agent=by_agent)

    # ---- defaults ---------------------------------------------------------------------------
    def defaults(self) -> list[dict[str, str]]:
        return self.default_apps.list()

    def set_default(
        self, task: str, *, app: str = "", url: str = "", browser: str = "", by_agent: bool = False
    ) -> dict[str, str]:
        return self.default_apps.set(task, app=app, url=url, browser=browser, by_agent=by_agent)

    def delete_default(self, task: str) -> bool:
        return self.default_apps.delete(task)

    # ---- undo & close -----------------------------------------------------------------------
    def undo(self, change_id: str) -> bool:
        return self._undo_stack.undo(change_id)

    def close(self) -> None:
        self._db.close()
