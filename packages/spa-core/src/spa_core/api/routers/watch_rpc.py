"""JSON-RPC handlers for watches, the proactive inbox, egress and reflexes (ADR-0060, ADR-0061).

Only the user creates, changes, tests or deletes a watch: these methods are the companion's.
"""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol

from spa_core.agent.proactive import ProactiveRunner
from spa_core.agent.reflex import ReflexCompiler
from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer, RpcError
from spa_core.services.watch_service import WatchService


class WatchApi(Protocol):
    watches: WatchService
    proactive: ProactiveRunner
    reflexes: ReflexCompiler

    def approve_proposal(self, params: dict[str, Any]) -> dict[str, Any]: ...
    def egress_summary(self) -> dict[str, Any]: ...


def _id(params: dict[str, Any], key: str, fallback: str | None = None) -> str:
    value = params.get(key)
    if (not isinstance(value, str) or not value) and fallback:
        value = params.get(fallback)
    if not isinstance(value, str) or not value:
        raise RpcError(-32602, f"{key} is required")
    return value


def _status(params: dict[str, Any]) -> str | None:
    value = params.get("status")
    return value if isinstance(value, str) and value else None


def _limit(params: dict[str, Any], default: int) -> int:
    value = params.get("limit", default)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _watch_fields(params: dict[str, Any]) -> dict[str, Any]:
    nested = params.get("watch")
    return dict(nested) if isinstance(nested, dict) else dict(params)


def register(server: EventServer, app: WatchApi, chat_lock: RLock) -> None:
    h = server.handle
    watches = app.watches
    h("watches.list", lambda p: checked(lambda: watches.list(_status(p))))
    h("watches.create", lambda p: checked(lambda: {"watch": watches.create(_watch_fields(p))}))
    h(
        "watches.update",
        lambda p: checked(
            lambda: {"watch": watches.update(_id(p, "watch_id", "id"), _watch_fields(p))}
        ),
    )
    h("watches.delete", lambda p: checked(lambda: watches.delete(_id(p, "watch_id", "id"))))
    h("watches.test", lambda p: checked(lambda: watches.test_watch(_id(p, "watch_id", "id"))))

    def set_paused(p: dict[str, Any]) -> Any:
        paused = p.get("paused") is True
        if p.get("watch_id") is None and p.get("id") is None:
            return watches.set_paused_all(paused)
        return {"watch": watches.set_paused(_id(p, "watch_id", "id"), paused)}

    h("watches.set_paused", lambda p: checked(lambda: set_paused(p)))

    def open_item(p: dict[str, Any]) -> Any:
        with chat_lock:  # opening switches the chat, like chats.open
            return checked(lambda: app.proactive.open_notice_in_chat(_id(p, "item_id")))

    def inbox_status(p: dict[str, Any]) -> str | None:
        explicit = _status(p)
        if explicit is not None:
            return explicit
        if p.get("include_read") is False:
            return "unread"
        return None

    h("proactive.inbox", lambda p: checked(lambda: watches.inbox(inbox_status(p), _limit(p, 50))))
    h("proactive.open", open_item)
    h(
        "proactive.snooze",
        lambda p: checked(lambda: watches.snooze(_id(p, "item_id"), p.get("minutes", 60))),
    )
    h("proactive.dismiss", lambda p: checked(lambda: watches.dismiss(_id(p, "item_id"))))
    h("proactive.approve_proposal", lambda p: checked(lambda: app.approve_proposal(p)))
    h("egress.summary", lambda p: app.egress_summary())
    h("reflex.list", lambda p: {"reflexes": app.reflexes.list()})
    h(
        "reflex.set_enabled",
        lambda p: checked(
            lambda: {"reflex": app.reflexes.set_enabled(_id(p, "skill"), p.get("on") is True)}
        ),
    )
