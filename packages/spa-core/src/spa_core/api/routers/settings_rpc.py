"""JSON-RPC handlers for settings, approval mode, tool listing, and audit log."""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol

from spa_core.api.server import EventServer, RpcError
from spa_core.config import Settings, mcp_url_problem
from spa_core.config.companion import check_shortcuts
from spa_core.config.settings import APPROVAL_MODES
from spa_core.integrations.mcp import server_name_problem
from spa_core.policy import always_asks, effective_risk, may_always_allow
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
        if t.remote_name:
            d["remote_name"] = t.remote_name
        d["enabled"] = t.name not in off
        d["effective_risk"] = effective_risk(t, {}, settings.risk_overrides)
        d["always_allow"] = t.permission_key in settings.always_allow
        d["spa"]["always_asks"] = always_asks(t)
        tools.append(d)
    return {"tools": tools}


def settings_snapshot(app: SettingsApi) -> dict[str, Any]:
    with app.settings_lock:
        return {"settings": app.settings.to_dict(), "revision": app.settings_revision}


def _validate_settings(app: SettingsApi, values: dict[str, Any]) -> Settings:
    if not isinstance(values, dict):
        raise RpcError(-32602, "settings must be an object")
    companion = values.get("companion")
    if isinstance(companion, dict) and "shortcuts" in companion:
        # A changed key is refused, never silently replaced (ADR-0062); loading is lenient.
        try:
            check_shortcuts(companion["shortcuts"])
        except ValueError as exc:
            raise RpcError(-32602, str(exc)) from exc
    new = Settings.from_dict(values)
    # Trust is given by skills.trust, which checks what the user saw (ADR-0079).
    new.skills_trusted = dict(app.settings.skills_trusted)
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


NESTED = ("model", "cloud", "companion")  # merged one level deep; lists are replaced
DEEPER = {"companion": ("shortcuts",)}  # merged one more level: a patch may name one shortcut


def settings_patch(app: SettingsApi, params: dict[str, Any]) -> dict[str, Any]:
    """Change only the given settings, keeping everything else as it is.

    The reply names the revision the patch was applied to (``previous_revision``), so a
    page with unsaved edits can tell whether anything else changed since it loaded."""
    patch = params.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise RpcError(-32602, "patch must be a non-empty object")
    with app.settings_lock:
        revision = params.get("revision")
        if revision is not None and revision != app.settings_revision:
            raise RpcError(-32001, "Settings changed in another window. Reload and try again.")
        current = app.settings.to_dict()
        unknown = sorted(set(patch) - set(current))
        if unknown:
            raise RpcError(-32602, f"unknown setting {unknown[0]!r}")
        merged = dict(current)
        for key, value in patch.items():
            if key in NESTED:
                if not isinstance(value, dict):
                    raise RpcError(-32602, f"{key} must be an object")
                unknown = sorted(set(value) - set(current[key]))
                if unknown:
                    raise RpcError(-32602, f"unknown setting {key}.{unknown[0]}")
                merged[key] = {**current[key], **value}
                for inner in DEEPER.get(key, ()):
                    part = value.get(inner)
                    if part is None:
                        continue
                    if not isinstance(part, dict):
                        raise RpcError(-32602, f"{key}.{inner} must be an object")
                    unknown = sorted(set(part) - set(current[key][inner]))
                    if unknown:
                        raise RpcError(-32602, f"unknown setting {key}.{inner}.{unknown[0]}")
                    merged[key][inner] = {**current[key][inner], **part}
            else:
                merged[key] = value
        try:
            new = _validate_settings(app, merged)
        except (TypeError, ValueError) as exc:
            raise RpcError(-32602, f"invalid setting: {exc}") from exc
        previous = app.settings_revision
        app.apply_settings(new)
        return {**settings_snapshot(app), "previous_revision": previous}


def set_approval_mode(app: SettingsApi, params: dict[str, Any]) -> dict[str, Any]:
    """Switch between Manual and Auto approvals (ADR-0027)."""
    mode = params.get("mode")
    if mode not in APPROVAL_MODES:
        raise RpcError(-32602, f"unknown approval mode {mode!r}")
    with app.settings_lock:
        new = Settings.from_dict({**app.settings.to_dict(), "approval_mode": mode})
        app.apply_settings(new)
    return {"mode": mode}


def clear_log(app: SettingsApi) -> dict[str, Any]:
    """Remove the activity log (ADR-0073). Only the user asks for this: no tool can."""
    try:
        app.audit.clear()
    except OSError as exc:
        raise RpcError(-32000, str(exc)) from exc
    return {"ok": True}


def register(server: EventServer, app: SettingsApi) -> None:
    h = server.handle
    h("settings.get", lambda p: app.settings.to_dict())
    h("settings.snapshot", lambda p: settings_snapshot(app))
    h("settings.set", lambda p: settings_set(app, p))
    h("settings.patch", lambda p: settings_patch(app, p))
    h("approvals.set_mode", lambda p: set_approval_mode(app, p))
    h("tools.list", lambda p: tools_list(app))
    h("audit.tail", lambda p: {"entries": app.audit.tail(int(p.get("n", 100)))})
    h("audit.clear", lambda p: clear_log(app))
