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
    settings_lock: RLock

    def approve_proposal(self, params: dict[str, Any]) -> dict[str, Any]: ...
    def save_routine(
        self, watch_id: str, steps: Any, *, expected_version: int | None = None
    ) -> dict[str, Any]: ...
    def save_skill_as_routine(self, params: dict[str, Any]) -> dict[str, Any]: ...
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
    if "watch" not in params:
        return dict(params)
    if not isinstance(nested, dict):
        raise ValueError("watch must be an object")
    fields = dict(nested)
    for key in ("expected_version", "revision", "review_mcp", "allow_local_task"):
        if key in params:
            if key in fields and (
                type(fields[key]) is not type(params[key]) or fields[key] != params[key]
            ):
                raise ValueError(f"Conflicting {key} values")
            fields[key] = params[key]
    return fields


def register(server: EventServer, app: WatchApi, chat_lock: RLock) -> None:
    h = server.handle
    watches = app.watches

    def create(p: dict[str, Any]) -> dict[str, Any]:
        fields = _watch_fields(p)
        for key in ("grant_mcp_read", "status"):
            if key in p:
                fields[key] = p[key]
        if fields.get("kind") == "mcp" and fields.get("grant_mcp_read") is True:
            with app.settings_lock:
                return {"watch": watches.create(fields)}
        return {"watch": watches.create(fields)}

    def automations_list(_p: dict[str, Any]) -> dict[str, Any]:
        grants = watches.mcp_grants()["grants"]
        state = watches.list()
        return {
            "watches": state["watches"], "mcp_grants": grants,
            "reflexes": app.reflexes.list(), "ask_later": watches.ask_later_list()["items"],
            "paused": state["paused"], "proactivity_level": state["proactivity_level"],
        }  # fmt: skip

    h("automations.list", automations_list)
    h("watches.list", lambda p: checked(lambda: watches.list(_status(p))))
    h("watches.sources", lambda p: watches.sources())
    h("watches.preview", lambda p: checked(lambda: watches.preview(_watch_fields(p))))
    h(
        "watches.save_routine",
        lambda p: checked(
            lambda: app.save_routine(
                _id(p, "watch_id"), p.get("steps"), expected_version=p.get("expected_version")
            )
        ),
    )
    h("skills.save_as_routine", lambda p: checked(lambda: app.save_skill_as_routine(p)))
    h("watches.create", lambda p: checked(lambda: create(p)))
    h(
        "watches.update",
        lambda p: checked(
            lambda: {
                "watch": watches.update(
                    _id(p, "watch_id", "id"),
                    _watch_fields(p),
                    bind_analysis=app.proactive.analysis_scope
                    if p.get("allow_local_task") is True
                    else None,
                )
            }
        ),
    )
    h(
        "watches.delete",
        lambda p: checked(
            lambda: watches.delete(
                _id(p, "watch_id", "id"), expected_version=p.get("expected_version")
            )
        ),
    )
    h("watches.test", lambda p: checked(lambda: watches.test_watch(_id(p, "watch_id", "id"))))
    h("watches.mcp_tools", lambda p: watches.mcp_tools())
    h("watches.mcp_grants", lambda p: watches.mcp_grants())

    def grant_mcp_read(p: dict[str, Any]) -> dict[str, Any]:
        arguments = p.get("arguments", {})
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be an object")
        watch_id = _id(p, "watch_id") if "watch_id" in p else None
        with app.settings_lock:
            return {"grant": watches.grant_mcp_read(_id(p, "tool"), arguments, watch_id)}

    h("watches.grant_mcp_read", lambda p: checked(lambda: grant_mcp_read(p)))
    h(
        "watches.revoke_mcp_grant",
        lambda p: {"revoked": watches.revoke_mcp_grant(_id(p, "grant_id"))},
    )

    def set_paused(p: dict[str, Any]) -> Any:
        paused = p.get("paused")
        if not isinstance(paused, bool):
            raise ValueError("paused must be true or false")
        if p.get("watch_id") is None and p.get("id") is None:
            return watches.set_paused_all(paused)
        return {
            "watch": watches.set_paused(
                _id(p, "watch_id", "id"), paused, expected_version=p.get("expected_version")
            )
        }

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

    h(
        "proactive.inbox",
        lambda p: checked(lambda: watches.inbox(inbox_status(p), _limit(p, 50), p.get("before"))),
    )
    h("proactive.presented", lambda p: checked(lambda: watches.presented(p.get("item_ids"))))
    h("proactive.redeliver", lambda p: checked(watches.redeliver))
    h("proactive.attention", lambda p: checked(watches.attention))
    h("proactive.open", open_item)
    h("proactive.summarize", lambda p: checked(lambda: app.proactive.summarize(_id(p, "item_id"))))

    def run_ask_later(p: dict[str, Any]) -> dict[str, Any]:
        with chat_lock:
            return checked(
                lambda: app.proactive.run_ask_later(_id(p, "ask_later_id"), p.get("confirm"))
            )

    h("proactive.ask_later_list", lambda p: watches.ask_later_list())
    h("proactive.ask_later_run", run_ask_later)
    h(
        "proactive.ask_later_dismiss",
        lambda p: checked(lambda: watches.ask_later_dismiss(_id(p, "ask_later_id"))),
    )
    h(
        "proactive.snooze",
        lambda p: checked(lambda: watches.snooze(_id(p, "item_id"), p.get("minutes", 60))),
    )
    h("proactive.dismiss", lambda p: checked(lambda: watches.dismiss(_id(p, "item_id"))))
    h("proactive.approve_proposal", lambda p: checked(lambda: app.approve_proposal(p)))
    h(
        "proactive.decline_proposal",
        lambda p: checked(
            lambda: watches.decline_proposal(_id(p, "watch_id"), _id(p, "review_token"))
        ),
    )
    h("egress.summary", lambda p: app.egress_summary())
    h("reflex.list", lambda p: {"reflexes": app.reflexes.list()})
    h(
        "reflex.set_enabled",
        lambda p: checked(
            lambda: {"reflex": app.reflexes.set_enabled(_id(p, "skill"), p.get("on") is True)}
        ),
    )
