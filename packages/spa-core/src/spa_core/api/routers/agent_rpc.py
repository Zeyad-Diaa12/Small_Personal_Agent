"""JSON-RPC handlers for the agent lifecycle, chats, approvals, and Undo task."""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol

from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.undo import TaskUndo
from spa_core.api.server import EventServer


class AgentApi(Protocol):
    agent: Agent
    chats: ChatSession
    task_undo: TaskUndo

    def state(self) -> dict[str, Any]: ...
    def stop_browser_jobs(self) -> None: ...


def _attachments(raw: Any) -> list[dict[str, Any]] | None:
    """Images and files sent with a message (ADR-0049); the agent checks each one."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("attachments must be a list")
    return [a if isinstance(a, dict) else {"kind": "?"} for a in raw]


def register(server: EventServer, app: AgentApi, chat_lock: RLock) -> None:
    def with_chat(call: Any) -> Any:
        with chat_lock:
            return call()

    agent, chats, h = app.agent, app.chats, server.handle
    h("state.get", lambda p: app.state())
    h(
        "instruction.submit",
        lambda p: with_chat(
            lambda: agent.submit(str(p.get("text", "")), _attachments(p.get("attachments")))
        ),
    )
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
    h("agent.stop", lambda p: (agent.stop(), app.stop_browser_jobs())[0])
    h("agent.resume", lambda p: agent.unstop())
    h("chat.clear", lambda p: with_chat(chats.new))  # older companions: same as a new chat
    h("chats.current", lambda p: chats.current())
    h("chats.list", lambda p: chats.list())
    h("chats.new", lambda p: with_chat(chats.new))
    h("chats.open", lambda p: with_chat(lambda: chats.open(str(p["id"]))))
    h("chats.rename", lambda p: chats.rename(str(p["id"]), str(p["title"])))
    h("chats.delete", lambda p: with_chat(lambda: chats.delete(str(p["id"]))))
    h("chats.delete_all", lambda p: {"deleted": with_chat(chats.delete_all)})
    # Undo task, from the task report (ADR-0045): no task starts or chat switches meanwhile.
    h("tasks.undo", lambda p: with_chat(lambda: app.task_undo.undo(str(p["undo_key"]))))
