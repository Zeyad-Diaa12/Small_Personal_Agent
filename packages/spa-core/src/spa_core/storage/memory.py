"""Memory (ADR-0018, ADR-0036): the user's profile and saved facts, in local SQLite.

- **Profile** ("About you"): a few named fields the user fills in. SPA may set the short ones
  when the user tells it; the long ones (about you, how to reply) only the user edits.
- **Facts**: short notes about the user, written in Settings or saved by SPA in a chat.

Text that looks like a secret is refused everywhere (secrets are never stored). Every change
made through ``remember``, ``forget`` or ``set_profile`` can be undone while the core runs.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SECRET = re.compile(
    r"(?i)(password|passwort|passcode|\bpin\b|api[_ -]?key|secret|token|private key|"
    r"-----BEGIN|\b(?:\d[ -]?){13,19}\b|\biban\b)"
)


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    limit: int
    agent: bool  # whether SPA may set it (short, one-line fields only)
    hint: str = ""
    # When set, the only values allowed (besides empty, for not set).
    choices: tuple[str, ...] = ()


PROFILE: tuple[Field, ...] = (
    Field("name", "Name", 80, True, "Your full name."),
    Field("preferred_name", "What SPA calls you", 80, True, "A first name or nickname."),
    Field("pronouns", "Pronouns", 80, True, choices=("he/him", "she/her")),
    Field("job_title", "Job title", 80, True),
    Field("location", "Where you are", 80, True, "A city or country, for time and places."),
    Field("languages", "Languages", 80, True),
    Field("interests", "Likes and interests", 200, True),
    Field("about", "About you", 600, False, "Anything SPA should know. Only you can edit it."),
    Field("reply_style", "How SPA should reply", 300, False, "Only you can edit it."),
)
FIELDS = {f.key: f for f in PROFILE}
AGENT_FIELDS = tuple(f.key for f in PROFILE if f.agent)

# Every fact goes to the model while all of them fit this many characters (ADR-0036 §2).
ALL_FACTS_CHARS = 1500
FACTS_RANKED = 8
FACT_CHARS = 300
UNDO_KEPT = 50

# Default apps and sites (ADR-0044): empty slots the Default apps page starts with, the
# limits, and the browsers a site may name (those open_url takes), by id and shown name.
STARTER_TASKS = ("Email", "Music", "Video", "Notes", "Chat", "Calendar", "Maps", "Web browser")
MAX_DEFAULTS = 30
TASK_CHARS, APP_CHARS, URL_CHARS = 40, 80, 200
BROWSERS = {"edge": "Edge", "chrome": "Chrome", "brave": "Brave", "firefox": "Firefox"}
_BROWSER_NAMES = {
    **{k: k for k in BROWSERS},
    **{v.lower(): k for k, v in BROWSERS.items()},
    "microsoft edge": "edge", "google chrome": "chrome", "mozilla firefox": "firefox",
}  # fmt: skip


def describe_default(d: dict[str, str]) -> str:
    """ "Music → Spotify", or "Email → https://mail.google.com in Brave"."""
    target = d["app"] or d["url"]
    where = f" in {BROWSERS[d['browser']]}" if d.get("browser") else ""
    return f"{d['task']} → {target}{where}"


class MemoryRefused(ValueError):
    pass


def check_text(text: str, limit: int, *, one_line: bool = True) -> str:
    """The cleaned text, or MemoryRefused when it is a secret or too long."""
    text = " ".join(text.split()) if one_line else text.strip()
    if len(text) > limit:
        raise MemoryRefused(f"That is longer than {limit} characters.")
    if _SECRET.search(text):
        raise MemoryRefused(
            "This looks like a password, key or card number; SPA never stores secrets."
        )
    return text


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_COMMON_WORDS = (
    "the and for are but not you your with this that what which who how why when where was "
    "were has have had can could would should will did does about from they them their its "
    "into than then there here some any all just also very mine"
)
_COMMON = frozenset(_COMMON_WORDS.split())


def _fts_query(text: str) -> str | None:
    """Plain words as quoted FTS5 terms joined with OR, so typed text is never FTS syntax.
    Common words are left out, so they don't bring up every fact."""
    words = [
        w
        for w in re.findall(r"\w+", text.casefold())
        if (len(w) > 2 or w.isdigit()) and w not in _COMMON
    ]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words[:16])) or None


class Memory:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            "CREATE TABLE IF NOT EXISTS notes ("
            " id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS profile ("
            " key TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS defaults ("
            " key TEXT PRIMARY KEY, task TEXT NOT NULL, app TEXT NOT NULL, url TEXT NOT NULL,"
            " browser TEXT NOT NULL, updated TEXT NOT NULL);"
        )
        columns = {r[1] for r in self._db.execute("PRAGMA table_info(notes)")}
        if "source" not in columns:  # notes from before ADR-0036 were all saved in chats
            self._db.execute("ALTER TABLE notes ADD COLUMN source TEXT NOT NULL DEFAULT 'chat'")
        self._fts = self._open_fts()
        self._db.commit()
        self._undo: OrderedDict[str, Callable[[], None]] = OrderedDict()
        # Told about every change (the app shows it in the chat and in Settings).
        self.listener: Callable[[dict[str, Any]], None] = lambda change: None

    def _open_fts(self) -> bool:
        try:
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5("
                "text, content='notes', content_rowid='id', "
                "tokenize='unicode61 remove_diacritics 2')"
            )
            self._db.execute("INSERT INTO notes_fts(notes_fts) VALUES ('rebuild')")
        except sqlite3.OperationalError:  # SQLite built without FTS5: word count instead
            return False
        return True

    # ---- facts ------------------------------------------------------------------------------
    def remember(self, text: str, *, source: str = "chat") -> int:
        """Save a fact; returns its id (an existing one for an exact repeat)."""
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
                (text, _now(), source),
            )
            note_id = int(cur.lastrowid or 0)
            if self._fts:
                self._db.execute(
                    "INSERT INTO notes_fts(rowid, text) VALUES (?, ?)", (note_id, text)
                )
            self._db.commit()
        if source == "chat":
            self._changed("saved", note_id=note_id, text=text, undo=lambda: self.delete(note_id))
        else:  # the user's own entry in Settings: nothing for a chat to show or undo
            self._notify({"action": "added", "id": note_id})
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
        self._notify({"action": "edited", "id": note_id})
        return True

    def delete(self, note_id: int) -> dict[str, Any] | None:
        """Delete a fact; returns it, or None when there was none."""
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
        """Delete a fact in a chat (can be undone)."""
        old = self.delete(note_id)
        if old is not None:
            self._changed(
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
        """Facts ranked against ``query``: FTS5 bm25 when there is FTS5, else shared words."""
        terms = _fts_query(query)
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
        """The facts to give the model with this task (ADR-0036 §2): all of them while they
        fit ``ALL_FACTS_CHARS``, else the best matches for the task's message."""
        notes = self.all()
        if sum(len(n["text"]) + 3 for n in notes) <= ALL_FACTS_CHARS:
            return notes
        return self.search(instruction)

    def forget_everything(self) -> None:
        """Delete every fact and the whole profile (only the user, from Settings)."""
        with self._lock:
            self._db.execute("DELETE FROM notes")
            self._db.execute("DELETE FROM profile")
            self._db.execute("DELETE FROM defaults")
            if self._fts:
                self._db.execute("INSERT INTO notes_fts(notes_fts) VALUES ('rebuild')")
            self._db.commit()
            self._undo.clear()
        self._notify({"action": "cleared"})

    # ---- profile ----------------------------------------------------------------------------
    def profile(self) -> dict[str, str]:
        with self._lock:
            rows = dict(self._db.execute("SELECT key, value FROM profile").fetchall())
        return {f.key: rows.get(f.key, "") for f in PROFILE}

    def set_profile(self, key: str, value: str, *, by_agent: bool = False) -> str:
        """Set one field ("" clears it); returns the stored text. SPA may set only the short
        fields (ADR-0036 §1)."""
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
        previous = self._write_profile(key, value)
        if by_agent:
            self._changed(
                "profile", field=key, label=spec.label, text=value, previous=previous,
                undo=lambda: self._write_profile(key, previous),
            )  # fmt: skip
        else:
            self._notify({"action": "profile", "field": key})
        return value

    def _write_profile(self, key: str, value: str) -> str:
        with self._lock:
            row = self._db.execute("SELECT value FROM profile WHERE key = ?", (key,)).fetchone()
            if value:
                self._db.execute(
                    "INSERT INTO profile (key, value, updated) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated = excluded.updated",
                    (key, value, _now()),
                )
            else:
                self._db.execute("DELETE FROM profile WHERE key = ?", (key,))
            self._db.commit()
        return row[0] if row else ""

    # ---- default apps and sites (ADR-0044) --------------------------------------------------
    def defaults(self) -> list[dict[str, str]]:
        """The defaults, by task name."""
        with self._lock:
            rows = self._db.execute(
                "SELECT task, app, url, browser FROM defaults ORDER BY key"
            ).fetchall()
        return [{"task": r[0], "app": r[1], "url": r[2], "browser": r[3]} for r in rows]

    def set_default(
        self, task: str, *, app: str = "", url: str = "", browser: str = "", by_agent: bool = False
    ) -> dict[str, str]:
        """Use an app, or a website (in a browser, if named), for a kind of task. A task of the
        same name in any case is replaced. SPA's changes can be undone."""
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
        if wanted and wanted not in _BROWSER_NAMES:
            raise MemoryRefused(f"The browser can be {', '.join(BROWSERS.values())}.")
        entry = {"task": task, "app": app, "url": url, "browser": _BROWSER_NAMES.get(wanted, "")}
        key = task.casefold()
        with self._lock:
            count = self._db.execute("SELECT COUNT(*) FROM defaults").fetchone()[0]
            exists = self._db.execute("SELECT 1 FROM defaults WHERE key = ?", (key,)).fetchone()
        if not exists and count >= MAX_DEFAULTS:
            raise MemoryRefused(f"There can be at most {MAX_DEFAULTS} default apps.")
        previous = self._write_default(key, entry)
        if by_agent:
            self._changed(
                "default", task=task, text=describe_default(entry),
                undo=lambda: self._write_default(key, previous),
            )  # fmt: skip
        else:
            self._notify({"action": "default", "task": task})
        return entry

    def delete_default(self, task: str) -> bool:
        """Remove a default (only the user, from Settings)."""
        if self._write_default(" ".join(task.split()).casefold(), None) is None:
            return False
        self._notify({"action": "default", "task": task})
        return True

    def _write_default(self, key: str, entry: dict[str, str] | None) -> dict[str, str] | None:
        """Write or delete one default; returns the one it replaced."""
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
                    (key, entry["task"], entry["app"], entry["url"], entry["browser"], _now()),
                )
            else:
                self._db.execute("DELETE FROM defaults WHERE key = ?", (key,))
            self._db.commit()
        return dict(zip(("task", "app", "url", "browser"), row, strict=True)) if row else None

    # ---- undo -------------------------------------------------------------------------------
    def undo(self, change_id: str) -> bool:
        """Undo a change SPA made in a chat; False when it is unknown (or the core restarted)."""
        with self._lock:
            revert = self._undo.pop(change_id, None)
        if revert is None:
            return False
        revert()
        self._notify({"action": "undone", "change_id": change_id})
        return True

    def close(self) -> None:
        self._db.close()

    # ---- helpers ----------------------------------------------------------------------------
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

    def _changed(self, action: str, *, undo: Callable[[], Any], **change: Any) -> None:
        change_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._undo[change_id] = undo
            while len(self._undo) > UNDO_KEPT:
                self._undo.popitem(last=False)
        if "note_id" in change:
            change["id"] = change.pop("note_id")
        self._notify({"action": action, "change_id": change_id, **change})

    def _notify(self, change: dict[str, Any]) -> None:
        # A failing listener must never undo a saved change.
        with contextlib.suppress(Exception):
            self.listener(change)
