"""Past chats in local SQLite (ADR-0018 note, 2026-12-02): what the chat showed and what the
model remembers of it, so the user can go back to a conversation.

Each chat keeps two kinds of items:

- ``event``: the agent events the chat window shows (``instruction.received``,
  ``tool.finished`` and so on), with long strings clipped. Replaying them rebuilds the
  transcript.
- ``history``: the model's own clipped history of the chat (one item, replaced after each task).
- ``taint``: whether that history read text written by others (ADR-0027), saved with it.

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
            self._db.commit()
        return cur.rowcount > 0

    def delete_all(self) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM chats")
            self._db.commit()
        return cur.rowcount

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM chats").fetchone()[0])

    # ---- items ---------------------------------------------------------------------------------
    def add_event(self, chat_id: str, method: str, params: dict[str, Any]) -> None:
        payload = {
            "method": method,
            "params": clip_strings(params),
            "time": int(time.time() * 1000),
        }
        with self._lock:
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'event', ?)",
                (chat_id, json.dumps(payload, ensure_ascii=False)),
            )
            self._db.execute("UPDATE chats SET updated = ? WHERE id = ?", (_now(), chat_id))
            self._db.commit()

    def events(self, chat_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'event' ORDER BY seq",
                (chat_id,),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def save_history(self, chat_id: str, messages: list[Message], tainted: bool = False) -> None:
        """Replace the chat's history; ``tainted`` records that it read text written by
        others (ADR-0027), so Auto mode keeps asking when the chat is reopened."""
        payload = json.dumps([message_to_dict(m) for m in messages], ensure_ascii=False)
        with self._lock:
            self._db.execute(
                "DELETE FROM items WHERE chat_id = ? AND kind IN ('history', 'taint')", (chat_id,)
            )
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'history', ?)",
                (chat_id, payload),
            )
            self._db.execute(
                "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'taint', ?)",
                (chat_id, json.dumps(bool(tainted))),
            )
            self._db.commit()

    def tainted(self, chat_id: str) -> bool | None:
        """Whether the chat read text written by others; None for a chat saved before SPA
        recorded it."""
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM items WHERE chat_id = ? AND kind = 'taint'"
                " ORDER BY seq DESC LIMIT 1",
                (chat_id,),
            ).fetchone()
        return bool(json.loads(row[0])) if row else None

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
