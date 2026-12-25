"""JSON-RPC handlers for the agent lifecycle, chats, approvals, and Undo task."""

from __future__ import annotations

import base64
from threading import RLock
from typing import Any, Protocol

from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.undo import TaskUndo
from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer


class AgentApi(Protocol):
    agent: Agent
    chats: ChatSession
    task_undo: TaskUndo

    def state(self) -> dict[str, Any]: ...
    def stop_browser_jobs(self) -> None: ...
    def kill_switch(self) -> None: ...
    def fast_path(
        self, text: str, attachments: list[dict[str, Any]] | None
    ) -> dict[str, Any] | None: ...


def _attachments(raw: Any) -> list[dict[str, Any]] | None:
    """Images and files sent with a message (ADR-0049); the agent checks each one."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("attachments must be a list")
    return [a if isinstance(a, dict) else {"kind": "?"} for a in raw]


def _chat_id(params: dict[str, Any]) -> str | None:
    value = params.get("chat_id")
    if value is not None and not isinstance(value, str):
        raise ValueError("chat_id must be a string")
    return value or None


def _limit(params: dict[str, Any]) -> int:
    value = params.get("limit", 10)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("limit must be a number")
    return max(1, min(value, 50))


def register(server: EventServer, app: AgentApi, chat_lock: RLock) -> None:
    def with_chat(call: Any) -> Any:
        with chat_lock:
            return call()

    def submit(p: dict[str, Any]) -> Any:
        text = str(p.get("text", ""))
        attachments = _attachments(p.get("attachments"))
        # SPA's own commands and the user's enabled reflexes run without the model (ADR-0061).
        fast = app.fast_path(text, attachments)
        if fast is not None:
            return fast
        return agent.submit(text, attachments)

    def undo(p: dict[str, Any]) -> Any:
        return checked(lambda: app.task_undo.undo(str(p["undo_key"]), _chat_id(p)))

    def picture(p: dict[str, Any]) -> dict[str, Any]:
        """One picture the model looked at (ADR-0081): gone once SPA closed or newer ones came."""
        image = app.chats.pictures.get(str(p["id"]))
        if image is None:
            return {"kept": False}
        data = base64.b64encode(image.data).decode("ascii")
        return {"kept": True, "mime": image.mime, "data": data}

    agent, chats, h = app.agent, app.chats, server.handle
    h("state.get", lambda p: app.state())
    h("instruction.submit", lambda p: with_chat(lambda: submit(p)))
    h(
        "approval.respond",
        lambda p: agent.respond(
            str(p["approval_id"]), str(p["answer"]), str(p.get("scope", "once"))
        ),
    )
    h("task.pause", lambda p: agent.pause())
    h("task.resume", lambda p: agent.resume())
    h("task.cancel", lambda p: (agent.cancel(), app.stop_browser_jobs())[0])
    h("task.continue", lambda p: agent.continue_task())
    h("agent.stop", lambda p: app.kill_switch())  # also pauses every watch (ADR-0060)
    h("agent.resume", lambda p: agent.unstop())
    h("chat.clear", lambda p: with_chat(chats.new))  # older companions: same as a new chat
    h("chats.current", lambda p: chats.current())
    h("chats.list", lambda p: chats.list())
    h("chats.picture", picture)
    h("chats.new", lambda p: with_chat(chats.new))
    h("chats.open", lambda p: with_chat(lambda: chats.open(str(p["id"]))))
    h("chats.rename", lambda p: chats.rename(str(p["id"]), str(p["title"])))
    h("chats.delete", lambda p: with_chat(lambda: chats.delete(str(p["id"]))))
    h("chats.delete_all", lambda p: {"deleted": with_chat(chats.delete_all)})
    # Undo task, from the task report (ADR-0045): no task starts or chat switches meanwhile.
    h("tasks.undo", lambda p: with_chat(lambda: undo(p)))
    h("task.undo", lambda p: with_chat(lambda: undo(p)))
    h(
        "tasks.undoable",
        lambda p: checked(lambda: {"tasks": chats.undoable_tasks(_chat_id(p), _limit(p))}),
    )
