"""JSON-RPC handlers for settings, approval mode, tool listing, and audit log."""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol

from spa_core.api.server import EventServer, RpcError
from spa_core.config import Settings, mcp_url_problem
from spa_core.config.settings import APPROVAL_MODES
from spa_core.integrations.mcp import server_name_problem
from spa_core.policy import effective_risk, may_always_allow
from spa_core.storage import AuditLog
from spa_core.tools.base import RISKS
from spa_core.tools.registry import ToolRegistry


class SettingsApi(Protocol):
    settings: Settings
    settings_lock: RLock
    settings_revision: str
    tools: ToolRegistry
    audit: AuditLog

    def apply_settings(self, new: Settings) -> None: ...


def tools_list(app: SettingsApi) -> dict[str, Any]:
    settings = app.settings
    off = set(settings.disabled_tools)
    tools = []
    for t in app.tools.all():
        d = t.describe()
        d["enabled"] = t.name not in off
        d["effective_risk"] = effective_risk(t, {}, settings.risk_overrides)
        d["always_allow"] = t.permission_key in settings.always_allow
        tools.append(d)
    return {"tools": tools}


def settings_snapshot(app: SettingsApi) -> dict[str, Any]:
    with app.settings_lock:
        return {"settings": app.settings.to_dict(), "revision": app.settings_revision}


def _validate_settings(app: SettingsApi, values: dict[str, Any]) -> Settings:
    if not isinstance(values, dict):
        raise RpcError(-32602, "settings must be an object")
    new = Settings.from_dict(values)
    bad = [r for r in new.risk_overrides.values() if r not in RISKS]
    if bad:
        raise RpcError(-32602, f"unknown risk level {bad[0]!r}")
    for server in new.mcp_servers:
        problem = mcp_url_problem(server.url) if server.url and not server.command else None
        if problem:
            raise RpcError(-32602, f"MCP server '{server.name}': {problem}")
    ids = [s.id for s in new.mcp_servers]
    if len(set(ids)) != len(ids):
        raise RpcError(-32602, "two MCP servers have the same id")
    problem = server_name_problem(new.mcp_servers)
    if problem:
        raise RpcError(-32602, problem)
    by_name = {tool.permission_key: tool for tool in app.tools.all()}
    new.always_allow = [
        n
        for n in new.always_allow
        if n in by_name and may_always_allow(by_name[n], new.risk_overrides)
    ]
    return new


def settings_set(app: SettingsApi, params: dict[str, Any]) -> dict[str, Any]:
    with app.settings_lock:
        revision = params.get("revision")
        if revision is not None and revision != app.settings_revision:
            raise RpcError(-32001, "Settings changed in another window. Reload and try again.")
        new = _validate_settings(app, params["settings"])
        if revision is None:
            new.approval_mode = app.settings.approval_mode
        app.apply_settings(new)
        if revision is not None:
            return settings_snapshot(app)
        return app.settings.to_dict()


def set_approval_mode(app: SettingsApi, params: dict[str, Any]) -> dict[str, Any]:
    """Switch between Manual and Auto approvals (ADR-0027)."""
    mode = params.get("mode")
    if mode not in APPROVAL_MODES:
        raise RpcError(-32602, f"unknown approval mode {mode!r}")
    with app.settings_lock:
        new = Settings.from_dict({**app.settings.to_dict(), "approval_mode": mode})
        app.apply_settings(new)
    return {"mode": mode}


def register(server: EventServer, app: SettingsApi) -> None:
    h = server.handle
    h("settings.get", lambda p: app.settings.to_dict())
    h("settings.snapshot", lambda p: settings_snapshot(app))
    h("settings.set", lambda p: settings_set(app, p))
    h("approvals.set_mode", lambda p: set_approval_mode(app, p))
    h("tools.list", lambda p: tools_list(app))
    h("audit.tail", lambda p: {"entries": app.audit.tail(int(p.get("n", 100)))})
