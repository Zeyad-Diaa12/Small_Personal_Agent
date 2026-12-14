"""Undo task: reverse every file change a task made, from its chat's records (ADR-0045).

The user starts it from the task report, so it needs no approval card. It requires an idle agent,
checkpoints each reversal and leaves a ``task.undone`` event in the chat.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from spa_core.agent.chats import ChatSession
from spa_core.agent.events import Emit
from spa_core.storage.audit import AuditLog
from spa_core.tools.changes import UNDOABLE, Change, UndoResult, undo


class TaskUndo:
    def __init__(
        self,
        session: ChatSession,
        *,
        busy: Callable[[], bool],
        audit: AuditLog,
        emit: Emit,
        note_history: Callable[[str], None] = lambda text: None,
    ) -> None:
        self._session = session
        self._busy = busy
        self._audit = audit
        self._emit = emit
        self._lock = threading.Lock()
        self._in_progress: set[tuple[str, str]] = set()
        # Tells the model what Undo task did, so it does not rely on the old paths.
        self._note_history = note_history

    def undo(self, key: str, chat_id: str | None = None) -> dict[str, Any]:
        if self._busy():
            raise RuntimeError("Wait for the current task to finish, or cancel it, first.")
        chat_id = self._session.active if chat_id is None else chat_id
        if chat_id is None:
            raise ValueError("Open the chat of that task first.")
        lock_key = (chat_id, key)
        with self._lock:
            if lock_key in self._in_progress:
                raise RuntimeError("Undo is already running for that task.")
            self._in_progress.add(lock_key)
        try:
            return self._undo(key, chat_id)
        finally:
            with self._lock:
                self._in_progress.remove(lock_key)

    def _undo(self, key: str, chat_id: str) -> dict[str, Any]:
        if not self._session.claim_undo(key, chat_id):
            raise ValueError("That task was already undone.")
        entries = self._session.change_entries(key, chat_id)
        if not entries:
            raise ValueError("SPA has no changes of that task to undo.")

        def checkpoint(index: int) -> None:
            self._session.mark_change_undone(key, entries[index][0], chat_id)

        outcome = undo([Change.from_dict(change) for _, change in entries], on_resolved=checkpoint)
        remaining = sum(c.kind in UNDOABLE for c, _ in outcome.skipped)
        if remaining == 0:
            self._session.mark_undone(key, chat_id)
        result = {
            "task_id": f"undo-{key}",  # stored with the chat like a task's own events
            "undo_key": key,
            "chat_id": chat_id,
            "undone": len(outcome.undone),
            "remaining": remaining,
            "skipped": [{**c.summary(), "why": why} for c, why in outcome.skipped],
        }
        self._audit.write(
            "task_undone",
            chat_id=chat_id,
            undo_key=key,
            undone=[c.summary() for c in outcome.undone],
            skipped=result["skipped"],
        )
        self._session.note("task.undone", result, chat_id)
        note = history_note(outcome)
        if chat_id == self._session.active:
            self._note_history(note)
        else:
            self._session.append_history_note(chat_id, note)
        self._emit("task.undone", result)
        return result


def history_note(outcome: UndoResult, limit: int = 12) -> str:
    """What the model is told after Undo task: each reversed change and each one left as it
    is, with full paths, since those are what its earlier messages named."""

    def line(c: Change) -> str:
        if c.kind == "moved":
            return f"{c.to} is back at {c.path}"
        if c.kind == "created":
            return f"{c.path} (made by that task) is gone again"
        return f"{c.path} is restored"

    lines = [f"- {line(c)}" for c in outcome.undone[:limit]]
    lines += [f"- left as it is: {c.path} ({why})" for c, why in outcome.skipped[:limit]]
    more = len(outcome.undone) + len(outcome.skipped) - len(lines)
    if more > 0:
        lines.append(f"- and {more} more")
    return (
        "(Note from SPA: the user pressed Undo task on an earlier task.\n" + "\n".join(lines) + ")"
    )
