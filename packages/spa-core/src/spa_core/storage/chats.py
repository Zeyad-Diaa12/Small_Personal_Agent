"""Past chats in local SQLite (ADR-0018 note, 2026-12-02): what the chat showed and what the
model remembers of it, so the user can go back to a conversation.

Each chat keeps two kinds of items:

- ``event``: the agent events the chat window shows (``instruction.received``,
  ``tool.finished`` and so on), with long strings clipped. Replaying them rebuilds the
  transcript.
- ``history``: the model's own clipped history of the chat (one item, replaced after each task).
- ``taint``: whether that history read text written by others (ADR-0027), saved with it.

The messages a chat shows (the user's, SPA's and clipped tool results) are also indexed in an
FTS5 table, ``recall``, so SPA can look back at the parts of a long chat it only has a summary of
(ADR-0034). The index row of an event has the event's ``seq`` as its rowid. It is built from the
stored events, so it is rebuilt when missing, and it goes when its chat goes.

Nothing leaves this computer. The user can rename or delete one chat, or delete them all.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from spa_model import Message, ToolCall

MAX_STRING = 2_000  # characters kept of any string in a stored event
MAX_TITLE = 80

# Recall (ADR-0034): what of each stored event is indexed, as (speaker, field). A tool result's
# speaker is ``tool:<name>``. Recall's own results are never indexed, so it can't find itself.
INDEXED = {
    "instruction.received": ("user", "text"),
    "agent.message": ("assistant", "text"),
    "task.completed": ("assistant", "answer"),
    "tool.finished": ("tool", "preview"),
}
NOT_INDEXED_TOOLS = frozenset({"recall_chat"})
RECALL_VERSION = "1"  # bump to rebuild every chat's index on the next start


def index_entry(method: str, params: dict[str, Any]) -> tuple[str, str] | None:
    """(speaker, text) to index for a stored event, or None."""
    spec = INDEXED.get(method)
    if spec is None:
        return None
    speaker, field = spec
    if speaker == "tool":
        name = str(params.get("tool") or "")
        if not name or name in NOT_INDEXED_TOOLS:
            return None
        speaker = f"tool:{name}"
    text = params.get(field)
    if not isinstance(text, str) or not text.strip():
        return None
    return speaker, text


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def clip_strings(value: Any, limit: int = MAX_STRING) -> Any:
    """``value`` with every string cut to ``limit`` characters (events can carry whole files)."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {k: clip_strings(v, limit) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clip_strings(v, limit) for v in value]
    return value


def message_to_dict(m: Message) -> dict[str, Any]:
    return {
        "role": m.role,
        "content": m.content,
        "tool_calls": [
            {"name": c.name, "arguments": c.arguments, "raw": c.raw_arguments, "id": c.id}
            for c in m.tool_calls
        ],
        "tool_call_id": m.tool_call_id,
    }


def message_from_dict(d: dict[str, Any]) -> Message:
    calls = tuple(
        ToolCall(c["name"], c.get("arguments"), c.get("raw"), c.get("id"))
        for c in d.get("tool_calls") or []
    )
    return Message(d["role"], d.get("content", ""), calls, d.get("tool_call_id"))


def title_from(text: str) -> str:
    """A chat's first title: the start of its first message, on one line."""
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= MAX_TITLE else one_line[: MAX_TITLE - 1] + "…"


class ChatStore:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            "PRAGMA foreign_keys = ON;"
            "CREATE TABLE IF NOT EXISTS chats ("
            " id TEXT PRIMARY KEY, title TEXT NOT NULL,"
            " created TEXT NOT NULL, updated TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS items ("
            " chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,"
            " seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL);"
            "CREATE INDEX IF NOT EXISTS items_chat ON items (chat_id, kind);"
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);"
        )
        self._db.commit()
        self.recall_ready = self._open_recall()

    def _open_recall(self) -> bool:
        """Create the recall index, filling it from the stored events when it is new or older
        than this version (the migration on start). False if SQLite has no FTS5: recall is
        then off, and everything else works."""
        try:
            existed = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recall'"
            ).fetchone()
            self._db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS recall USING fts5("
                "text, chat_id UNINDEXED, speaker UNINDEXED, time UNINDEXED,"
                " tokenize = 'unicode61 remove_diacritics 2')"
            )
        except sqlite3.OperationalError:
            return False
        row = self._db.execute("SELECT value FROM meta WHERE key = 'recall_version'").fetchone()
        if not existed or not row or row[0] != RECALL_VERSION:
            self._rebuild_recall()
        return True

    def _rebuild_recall(self) -> None:
        self._db.execute("DELETE FROM recall")
        rows = self._db.execute(
            "SELECT seq, chat_id, payload FROM items WHERE kind = 'event' ORDER BY seq"
        ).fetchall()
        for seq, chat_id, payload in rows:
            event = json.loads(payload)
            method, params = event.get("method", ""), event.get("params") or {}
            self._index(seq, chat_id, method, params, int(event.get("time") or 0))
        self._db.execute(
            "INSERT INTO meta (key, value) VALUES ('recall_version', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (RECALL_VERSION,),
        )
        self._db.commit()

    def _index(
        self, seq: int, chat_id: str, method: str, params: dict[str, Any], time_ms: int
    ) -> None:
        entry = index_entry(method, params)
        if entry is not None:
            self._db.execute(
                "INSERT INTO recall (rowid, text, chat_id, speaker, time) VALUES (?, ?, ?, ?, ?)",
                (seq, entry[1], chat_id, entry[0], time_ms),
            )

    # ---- chats ---------------------------------------------------------------------------------
    def create(self, title: str) -> str:
        chat_id = uuid.uuid4().hex[:12]
        now = _now()
        with self._lock:
            self._db.execute(
                "INSERT INTO chats (id, title, created, updated) VALUES (?, ?, ?, ?)",
                (chat_id, title_from(title) or "New chat", now, now),
            )
            self._db.commit()
        return chat_id

    def get(self, chat_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, title, created, updated FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
        return dict(zip(("id", "title", "created", "updated"), row, strict=True)) if row else None

    def list(self) -> list[dict[str, Any]]:
        """Every chat, the most recently used first, with its number of messages."""
        with self._lock:
            rows = self._db.execute(
                "SELECT c.id, c.title, c.created, c.updated,"
                " (SELECT COUNT(*) FROM items i WHERE i.chat_id = c.id AND i.kind = 'event'"
                "  AND json_extract(i.payload, '$.method') = 'instruction.received')"
                " FROM chats c ORDER BY c.updated DESC"
            ).fetchall()
        keys = ("id", "title", "created", "updated", "messages")
        return [dict(zip(keys, r, strict=True)) for r in rows]

    def rename(self, chat_id: str, title: str) -> bool:
        title = title_from(title)
        if not title:
            raise ValueError("A chat needs a title.")
        with self._lock:
            cur = self._db.execute("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id))
            self._db.commit()
        return cur.rowcount > 0

    def delete(self, chat_id: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
            if self.recall_ready:
                self._db.execute("DELETE FROM recall WHERE chat_id = ?", (chat_id,))
            self._db.commit()
        return cur.rowcount > 0

    def delete_all(self) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM chats")
            if self.recall_ready:
                self._db.execute("DELETE FROM recall")
            self._db.commit()
        return cur.rowcount

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM chats").fetchone()[0])

    # ---- items ---------------------------------------------------------------------------------
    def add_event(self, chat_id: str, method: str, params: dict[str, Any]) -> int:
        """Store one event (and index its text for recall); returns its ``seq``."""
        payload = {
            "method": method,
            "params": clip_strings(params),
            "time": int(time.time() * 1000),
        }
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'event', ?)",
                (chat_id, json.dumps(payload, ensure_ascii=False)),
            )
            seq = int(cur.lastrowid or 0)
            if self.recall_ready:
                self._index(seq, chat_id, method, payload["params"], payload["time"])
            self._db.execute("UPDATE chats SET updated = ? WHERE id = ?", (_now(), chat_id))
            self._db.commit()
        return seq

    def search(
        self, chat_id: str, query: str, *, before: int | None = None, limit: int = 5
    ) -> list[dict[str, Any]]:
        """The indexed messages of one chat that match an FTS5 ``query`` (built by the caller
        from plain words, never raw user text), best first. ``before`` keeps only events stored
        before that ``seq``. Long messages come back as a snippet around the match."""
        if not self.recall_ready or not query:
            return []
        # snippet(): up to 48 words around the match in a long message.
        sql = (
            "SELECT rowid, speaker, time, text, snippet(recall, 0, '', '', ' … ', 48)"
            " FROM recall WHERE recall MATCH ? AND chat_id = ?"
        )
        args: list[Any] = [query, chat_id]
        if before is not None:
            sql += " AND rowid < ?"
            args.append(before)
        sql += " ORDER BY bm25(recall) LIMIT ?"
        args.append(limit)
        with self._lock:
            try:
                rows = self._db.execute(sql, args).fetchall()
            except sqlite3.OperationalError:
                return []  # a query FTS5 cannot parse finds nothing
        return [
            {"seq": r[0], "speaker": r[1], "time": r[2], "text": r[3], "snippet": r[4]}
            for r in rows
        ]

    # ---- file changes (ADR-0045) ---------------------------------------------------------------
    def add_change(self, chat_id: str, task: str, change: dict[str, Any]) -> None:
        """Keep one file change of a task with its chat, so the task can be undone while the
        chat exists; deleting the chat deletes its changes."""
        payload = json.dumps({"task": task, **change}, ensure_ascii=False)
        with self._lock:
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'change', ?)",
                (chat_id, payload),
            )
            self._db.commit()

    def changes(self, chat_id: str, task: str) -> list[dict[str, Any]]:
        """A task's file changes, oldest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'change' ORDER BY seq",
                (chat_id,),
            ).fetchall()
        found = [json.loads(r[0]) for r in rows]
        return [{k: v for k, v in c.items() if k != "task"} for c in found if c["task"] == task]

    def mark_undone(self, chat_id: str, task: str) -> bool:
        """Record that a task was undone; False if it already was."""
        with self._lock:
            done = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'undone'", (chat_id,)
            ).fetchall()
            if any(json.loads(r[0]).get("task") == task for r in done):
                return False
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'undone', ?)",
                (chat_id, json.dumps({"task": task})),
            )
            self._db.commit()
        return True

    def events(self, chat_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'event' ORDER BY seq",
                (chat_id,),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def save_history(
        self, chat_id: str, messages: list[Message], tainted: bool = False, private: bool = False
    ) -> None:
        """Replace the chat's history; ``tainted`` records that it read text written by
        others (ADR-0027) and ``private`` that it read the user's own data (ADR-0041), so the
        policy keeps both when the chat is reopened."""
        payload = json.dumps([message_to_dict(m) for m in messages], ensure_ascii=False)
        with self._lock:
            self._db.execute(
                "DELETE FROM items WHERE chat_id = ? AND kind IN ('history', 'taint', 'private')",
                (chat_id,),
            )
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'history', ?)",
                (chat_id, payload),
            )
            for kind, value in (("taint", tainted), ("private", private)):
                self._db.execute(
                    "INSERT INTO items (chat_id, kind, payload) VALUES (?, ?, ?)",
                    (chat_id, kind, json.dumps(bool(value))),
                )
            self._db.commit()

    def _mark(self, chat_id: str, kind: str) -> bool | None:
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = ?"
                " ORDER BY seq DESC LIMIT 1",
                (chat_id, kind),
            ).fetchone()
        return bool(json.loads(row[0])) if row else None

    def tainted(self, chat_id: str) -> bool | None:
        """Whether the chat read text written by others; None for a chat saved before SPA
        recorded it."""
        return self._mark(chat_id, "taint")

    def private(self, chat_id: str) -> bool | None:
        """Whether the chat read the user's own data; None for a chat saved before SPA
        recorded it."""
        return self._mark(chat_id, "private")

    def history(self, chat_id: str) -> list[Message]:
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'history'"
                " ORDER BY seq DESC LIMIT 1",
                (chat_id,),
            ).fetchone()
        return [message_from_dict(d) for d in json.loads(row[0])] if row else []

    # ---- the open chat, kept across restarts ---------------------------------------------------
    def active(self) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key = 'active'").fetchone()
        return row[0] if row and row[0] else None

    def set_active(self, chat_id: str | None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO meta (key, value) VALUES ('active', ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (chat_id,),
            )
            self._db.commit()
