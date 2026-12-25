"""The open chat: which one it is, recording it, and switching between chats.

The agent's events pass through ``record`` on their way to the companion. Those the chat window
shows are stored with the open chat, and a chat is created on its first message, so empty chats
never appear in the list. After each task the agent's clipped history is saved too, so opening an
old chat gives the model its context back. Switching is refused while a task runs.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Callable
from typing import Any

from spa_model import Image, Message

from spa_core.agent.attachments import Attached
from spa_core.agent.ending import TaskEnd, interrupted_note
from spa_core.agent.events import Emit
from spa_core.agent.pictures import Pictures
from spa_core.agent.state import Action
from spa_core.storage.chats import ChatStore

# Agent events the chat window shows, and so the ones a chat keeps.
RECORDED = frozenset(
    {
        "instruction.received",
        "agent.message",
        "agent.compacted",
        "agent.folded",
        "agent.recalled",
        "tool.started",
        "tool.finished",
        "tool.failed",
        "tool.pictures",  # their ids only (ADR-0081)
        "tool.blocked",
        "memory.changed",
        "approval.resolved",
        "task.completed",
        "task.failed",
        "task.cancelled",
        "task.report",  # what the task changed, with Undo task (ADR-0045)
    }
)


TASK_ENDS = frozenset({"task.completed", "task.failed", "task.cancelled"})
CLOSED = TaskEnd("error", "SPA closed while it was working on this.")


class ChatBusy(RuntimeError):
    """A chat cannot be switched or removed while a task runs in it."""


class ChatSession:
    def __init__(
        self,
        store: ChatStore,
        *,
        emit: Emit,
        load_history: Callable[[list[Message], bool | None, bool | None, bool | None], None],
        busy: Callable[[], bool],
        tainted: Callable[[], bool] = lambda: False,
        private: Callable[[], bool] = lambda: False,
        read_text: Callable[[], bool] = lambda: False,
    ) -> None:
        self._store = store
        self._emit = emit
        self._load_history = load_history
        self._busy = busy
        self._tainted = tainted
        self._private = private
        self._read_text = read_text
        self.active: str | None = None
        self.pictures = Pictures()  # what the model looked at, until SPA closes (ADR-0081)
        # Where the running task's events start in the open chat: recall searches only what
        # came before, since the task's own messages are in front of the model already.
        self._task_seq: dict[str, int] = {}

    def close(self) -> None:
        self._store.close()

    def restore(self) -> None:
        """Reopen the chat that was open when SPA last stopped, after telling every chat with
        a task SPA did not survive what became of it."""
        for interrupted in self._store.interrupted():
            # An unreadable chat or a full disk must not stop SPA's start. The notes stay.
            with contextlib.suppress(ValueError, sqlite3.Error):
                self._report_interrupted(interrupted)
        chat_id = self._store.active()
        if chat_id and self._store.get(chat_id):
            with contextlib.suppress(ValueError):  # an unreadable chat is not opened
                saved = self._saved(chat_id)
                self.active = chat_id
                self._load_history(*saved)

    def _report_interrupted(self, chat_id: str) -> None:
        """Close a task whose notes were left behind (ADR-0075). A step that was never settled
        may have happened. Nothing runs again by itself."""
        actions = [
            Action(a["call_id"], a["tool"], a["target"], a["outcome"] or "pending")
            for a in self._store.actions(chat_id)
            if a["tool"]  # the first note only says that a task began
        ]
        started: dict[str, Any] = {}
        ended = False
        for event in self._store.events(chat_id):
            if event["method"] == "instruction.received":
                started, ended = event["params"], False
            elif event["method"] in TASK_ENDS:
                ended = True
        text = str(started.get("text") or "")
        note = interrupted_note(actions, text)
        shown = (text + Attached(meta=started.get("attachments") or []).note()).strip()
        messages = [
            *self._store.history(chat_id),
            Message("user", shown),
            Message("assistant", note),
        ]
        task_id = started.get("task_id")
        events = [("agent.message", {"task_id": task_id, "text": note})]
        if not ended:
            failed = {"task_id": task_id, "error": CLOSED.why, "end": CLOSED.to_event()}
            events.append(("task.failed", failed))
        self._store.close_interrupted(chat_id, messages, events)

    # ---- recording -----------------------------------------------------------------------------
    def record(self, method: str, params: dict[str, Any], chat_id: str | None = None) -> None:
        """Store one agent event with the open chat (starting a chat on its first message)."""
        if method not in RECORDED or not params.get("task_id"):
            return
        chat_id = self.active if chat_id is None else chat_id
        if method in TASK_ENDS and chat_id not in self._task_seq:
            return  # the task has ended already
        if chat_id is None:
            if method != "instruction.received":
                return
            chat_id = self._store.create(str(params.get("text", "")))
            self._set_active(chat_id, reload=False)
        seq = self._store.record_event(chat_id, method, params)
        if method == "instruction.received":
            self._task_seq[chat_id] = seq
        elif method in TASK_ENDS:
            self._task_seq.pop(chat_id, None)

    def note(self, method: str, params: dict[str, Any], chat_id: str | None = None) -> None:
        """Store an event that happened outside a task (Undo task) with the open chat."""
        chat_id = self.active if chat_id is None else chat_id
        if chat_id is not None:
            self._store.record_event(chat_id, method, params)

    def keep_action(self, task: str, action: Action) -> None:
        """Note a step of the open chat's task before it runs, and settle it once it has."""
        if action.seq:
            self._store.settle_action(action.seq, action.state)
        elif self.active is not None:
            action.seq = self._store.note_action(
                self.active, task, action.call_id, action.tool, action.target
            )

    def keep_pictures(self, images: tuple[Image, ...]) -> list[str]:
        """Keep what a step showed the model with the open chat."""
        return self.pictures.keep(self.active, images)

    # ---- file changes, for Undo task (ADR-0045) ------------------------------------------------
    def record_change(self, key: str, change: dict[str, Any], chat_id: str | None = None) -> None:
        chat_id = self.active if chat_id is None else chat_id
        if chat_id is not None:
            self._store.record_change(chat_id, key, change)

    def changes(self, key: str, chat_id: str | None = None) -> list[dict[str, Any]]:
        chat_id = self.active if chat_id is None else chat_id
        return self._store.changes(chat_id, key) if chat_id is not None else []

    def change_entries(self, key: str, chat_id: str) -> list[tuple[int, dict[str, Any]]]:
        return self._store.change_entries(chat_id, key)

    def mark_change_undone(self, key: str, seq: int, chat_id: str) -> None:
        self._store.mark_change_undone(chat_id, key, seq)

    def claim_undo(self, key: str, chat_id: str | None = None) -> bool:
        """Check if Undo is available. TaskUndo serializes and checkpoints its attempts."""
        chat_id = self.active if chat_id is None else chat_id
        return chat_id is not None and not self._store.is_undone(chat_id, key)

    def mark_undone(self, key: str, chat_id: str | None = None) -> bool:
        chat_id = self.active if chat_id is None else chat_id
        return chat_id is not None and self._store.mark_undone(chat_id, key)

    def undoable_tasks(self, chat_id: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        return self._store.undoable_tasks(chat_id, limit)

    def append_history_note(self, chat_id: str, text: str) -> None:
        self._store.append_history_note(chat_id, text)

    def save_history(
        self, messages: list[Message], chat_id: str | None = None, *,
        tainted: bool | None = None, private: bool | None = None, read_text: bool | None = None,
    ) -> None:  # fmt: skip
        chat_id = self.active if chat_id is None else chat_id
        if chat_id is not None:
            if chat_id == self.active:
                if tainted is None:
                    tainted = self._tainted()
                if private is None:
                    private = self._private()
                if read_text is None:
                    read_text = self._read_text()
            else:
                if tainted is None:
                    tainted = self._store.tainted(chat_id) is not False
                if private is None:
                    private = self._store.private(chat_id) is not False
                if read_text is None:
                    saved = self._store.read_text(chat_id)
                    read_text = bool(messages) if saved is None else saved
            self._store.save_history(
                chat_id, messages, tainted=tainted, private=private, read_text=read_text
            )

    def _saved(self, chat_id: str) -> tuple[list[Message], bool | None, bool | None, bool | None]:
        return (
            self._store.history(chat_id),
            self._store.tainted(chat_id),
            self._store.private(chat_id),
            self._store.read_text(chat_id),
        )

    def recall(self, query: str, limit: int, chat_id: str | None = None) -> list[dict[str, Any]]:
        """Indexed messages of the open chat, and only that chat, from before the running
        task that match ``query`` (ADR-0034)."""
        chat_id = self.active if chat_id is None else chat_id
        if chat_id is None:
            return []
        return self._store.search(chat_id, query, before=self._task_seq.get(chat_id), limit=limit)

    def create_proactive_chat(
        self, title: str, source_label: str, notice_text: str, tainted: bool = True
    ) -> str:
        """Store a watch notice without changing the conversation open in the companion."""
        chat_id = self._store.create_proactive(title, source_label, notice_text, tainted=tainted)
        self._changed(reload=False)
        return chat_id

    # ---- commands from the companion -----------------------------------------------------------
    def current(self) -> dict[str, Any]:
        chat = self._store.get(self.active) if self.active else None
        if chat is None:
            return {"id": None, "title": None, "events": []}
        return {"id": chat["id"], "title": chat["title"], "events": self._store.events(chat["id"])}

    def list(self) -> dict[str, Any]:
        return {"chats": self._store.list(), "active": self.active}

    def new(self) -> None:
        """Start a fresh chat; the old one stays in the list."""
        self._check_idle()
        self._load_history([], False, False, False)
        self._set_active(None, reload=True)

    def open_notice(self, chat_id: str | None, title: str, source: str, text: str) -> str:
        """The RPC holds the chat lock. A busy turn must not create an orphan chat."""
        self._check_idle()
        if not chat_id or not self._store.get(chat_id):
            chat_id = self.create_proactive_chat(title, source, text, tainted=True)
        self.open(chat_id)
        return chat_id

    def open(self, chat_id: str) -> dict[str, Any]:
        self._check_idle()
        if self._store.get(chat_id) is None:
            raise ValueError("That chat no longer exists.")
        self._load_history(*self._saved(chat_id))
        self._set_active(chat_id, reload=True)
        return self.current()

    def rename(self, chat_id: str, title: str) -> None:
        if not self._store.rename(chat_id, title):
            raise ValueError("That chat no longer exists.")
        self._changed(reload=False)

    def delete(self, chat_id: str) -> None:
        if chat_id == self.active:
            self._check_idle()
            self._load_history([], False, False, False)
            self.active = None
            self._store.set_active(None)
        self._store.delete(chat_id)
        self.pictures.forget(chat_id)
        self._changed(reload=self.active is None)

    def delete_all(self) -> int:
        self._check_idle()
        removed = self._store.delete_all()
        self.pictures.clear()
        self._load_history([], False, False, False)
        self._set_active(None, reload=True)
        return removed

    # ---- internals -----------------------------------------------------------------------------
    def _check_idle(self) -> None:
        if self._busy():
            raise ChatBusy("Wait for the current task to finish, or cancel it, first.")

    def _set_active(self, chat_id: str | None, *, reload: bool) -> None:
        if chat_id != self.active and self.active is not None:
            self._task_seq.pop(self.active, None)
        self.active = chat_id
        self._store.set_active(chat_id)
        self._changed(reload=reload)

    def _changed(self, *, reload: bool) -> None:
        """Tell the companion; ``reload`` means the open chat's transcript must be rebuilt."""
        chat = self._store.get(self.active) if self.active else None
        self._emit(
            "chats.changed",
            {"active": self.active, "title": chat["title"] if chat else None, "reload": reload},
        )
