"""Undo task: reverse every file change a task made, from its chat's records (ADR-0045).

The user starts it from the task report, so it needs no approval card. It waits for a running
task, works once per task, writes the audit log and leaves a ``task.undone`` event in the chat,
so a reopened chat shows what was undone.
"""

from __future__ import annotations

from typing import Any

from spa_core.agent.chats import ChatSession
from spa_core.agent.events import Emit
from spa_core.storage.audit import AuditLog
from spa_core.tools.changes import Change, undo


class TaskUndo:
    def __init__(self, session: ChatSession, *, busy: Any, audit: AuditLog, emit: Emit) -> None:
        self._session = session
        self._busy = busy
        self._audit = audit
        self._emit = emit

    def undo(self, key: str) -> dict[str, Any]:
        if self._busy():
            raise RuntimeError("Wait for the current task to finish, or cancel it, first.")
        chat_id = self._session.active
        if chat_id is None:
            raise ValueError("Open the chat of that task first.")
        changes = [Change.from_dict(c) for c in self._session.changes(key)]
        if not changes:
            raise ValueError("SPA has no changes of that task to undo.")
        if not self._session.claim_undo(key):
            raise ValueError("That task was already undone.")
        outcome = undo(changes)
        result = {
            "task_id": f"undo-{key}",  # stored with the chat like a task's own events
            "undo_key": key,
            "undone": len(outcome.undone),
            "skipped": [{**c.summary(), "why": why} for c, why in outcome.skipped],
        }
        self._audit.write(
            "task_undone", undo_key=key, undone=[c.summary() for c in outcome.undone],
            skipped=result["skipped"],
        )  # fmt: skip
        self._session.note("task.undone", result)
        self._emit("task.undone", result)
        return result
