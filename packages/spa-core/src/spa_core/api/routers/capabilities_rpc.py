"""JSON-RPC handlers for computer use, MCP secrets/OAuth, browser, and skills."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer
from spa_core.config import Settings
from spa_core.integrations import cua, cua_tools, local_apps
from spa_core.integrations.mcp import McpManager
from spa_core.services.mcp_service import McpService
from spa_core.tools.registry import ToolRegistry


class CapabilitiesApi(Protocol):
    settings: Settings
    mcp: McpManager
    mcp_service: McpService
    tools: ToolRegistry

    def mcp_secrets(self) -> dict[str, Any]: ...
    def set_mcp_secret(self, server_id: str, kind: str, key: str, value: str) -> None: ...
    def delete_mcp_secret(self, server_id: str, kind: str, key: str) -> None: ...
    def mcp_sign_in(self, server_id: str) -> dict[str, Any]: ...
    def mcp_sign_out(self, server_id: str) -> None: ...
    def mcp_catalog(self) -> dict[str, Any]: ...
    def mcp_registry_search(self, query: str) -> dict[str, Any]: ...
    def mcp_open_link(self, url: str) -> dict[str, Any]: ...
    def mcp_connect(self, params: dict[str, Any]) -> dict[str, Any]: ...
    def mcp_cancel_connect(
        self,
        *,
        connect_id: str | None = None,
        url: str | None = None,
        server_id: str | None = None,
    ) -> dict[str, Any]: ...
    def mcp_disconnect(self, server_id: str) -> dict[str, Any]: ...
    def browser_status(self) -> dict[str, Any]: ...
    def browser_open_window(self) -> dict[str, Any]: ...
    def browser_clear_data(self) -> dict[str, Any]: ...
    def browser_sign_in(self, url: str = "") -> dict[str, Any]: ...
    def task_sign_in_window(self) -> dict[str, Any]: ...
    def browser_sites(self) -> dict[str, Any]: ...
    def browser_sign_out(self, site: str) -> dict[str, Any]: ...
    def skills_list(self) -> dict[str, Any]: ...
    def skill_get(self, name: str) -> dict[str, Any]: ...
    def skill_save(self, text: str, old_name: str | None) -> dict[str, Any]: ...
    def skill_delete(self, name: str) -> None: ...
    def skill_import(self, path: str) -> dict[str, Any]: ...
    def skill_set_enabled(self, name: str, on: bool) -> dict[str, Any]: ...
    def skill_trust(self, name: str, digest: str, on: bool) -> dict[str, Any]: ...


def computer_status(app: CapabilitiesApi) -> dict[str, Any]:
    """Install state, version and telemetry of cua-driver, and whether SPA is using it."""
    state = app.mcp.status.get(cua.SERVER, {"state": "off"})
    tools = [t for t in app.tools.by_name().values() if t.source == cua.SERVER]
    return {
        **cua.status(),
        "enabled": app.settings.computer_use,
        "connection": state,
        "offered": len(tools),
        "core": sorted(t.name.split("__", 1)[-1] for t in tools if not t.deferred),
        "held_back": cua_tools.HELD_BACK,
        "local_apps": sorted(local_apps.LOCAL_APPS),
    }


def register(server: EventServer, app: CapabilitiesApi) -> None:
    h = server.handle
    h("computer.status", lambda p: computer_status(app))
    h("mcp.secrets", lambda p: app.mcp_secrets())
    h(
        "mcp.set_secret",
        lambda p: checked(
            lambda: app.set_mcp_secret(
                str(p["server"]), str(p["kind"]), str(p["key"]), str(p["value"])
            )
        ),
    )
    h(
        "mcp.delete_secret",
        lambda p: checked(
            lambda: app.delete_mcp_secret(str(p["server"]), str(p["kind"]), str(p["key"]))
        ),
    )
    # The user's own app (ADR-0078). Nothing answers with a client secret.
    h(
        "mcp.auth_server",
        lambda p: checked(lambda: app.mcp_service.auth_server(str(p.get("url") or ""))),
    )
    h(
        "mcp.set_app_secret",
        lambda p: checked(
            lambda: app.mcp_service.set_app_secret(str(p["server_id"]), str(p["secret"]))
        ),
    )
    h(
        "mcp.delete_app_secret",
        lambda p: checked(lambda: app.mcp_service.delete_app_secret(str(p["server_id"]))),
    )
    h("mcp.sign_in", lambda p: checked(lambda: app.mcp_sign_in(str(p["server"]))))
    h("mcp.sign_out", lambda p: checked(lambda: app.mcp_sign_out(str(p["server"]))))
    h("mcp.catalog", lambda p: app.mcp_catalog())
    h(
        "mcp.registry_search",
        lambda p: checked(lambda: app.mcp_registry_search(str(p.get("query") or ""))),
    )
    h("mcp.open_link", lambda p: checked(lambda: app.mcp_open_link(str(p.get("url") or ""))))
    h("mcp.connect", lambda p: checked(lambda: app.mcp_connect(dict(p))))
    h(
        "mcp.cancel_connect",
        lambda p: checked(
            lambda: app.mcp_cancel_connect(
                connect_id=str(p["connect_id"]) if p.get("connect_id") else None,
                url=str(p["url"]) if p.get("url") else None,
                server_id=str(p["server"]) if p.get("server") else None,
            )
        ),
    )
    h("mcp.disconnect", lambda p: checked(lambda: app.mcp_disconnect(str(p["server"]))))
    h("browser.status", lambda p: app.browser_status())
    h("browser.open_window", lambda p: checked(app.browser_open_window))
    h("browser.clear_data", lambda p: checked(app.browser_clear_data))
    h("browser.sign_in", lambda p: checked(lambda: app.browser_sign_in(str(p.get("url") or ""))))
    # Only while a task waits on a sign-in: the page it stopped at, in a normal window (ADR-0050).
    h("task.sign_in_window", lambda p: checked(app.task_sign_in_window))
    h("browser.sites", lambda p: checked(app.browser_sites))
    h("browser.sign_out", lambda p: checked(lambda: app.browser_sign_out(str(p["site"]))))
    h("skills.list", lambda p: app.skills_list())
    h("skills.get", lambda p: checked(lambda: app.skill_get(str(p["name"]))))
    h(
        "skills.save",
        lambda p: checked(
            lambda: app.skill_save(
                str(p["text"]), str(p["old_name"]) if p.get("old_name") else None
            )
        ),
    )
    h("skills.delete", lambda p: checked(lambda: app.skill_delete(str(p["name"]))))
    h("skills.import", lambda p: checked(lambda: app.skill_import(str(p["path"]))))
    h(
        "skills.set_enabled",
        lambda p: checked(lambda: app.skill_set_enabled(str(p["name"]), p.get("enabled") is True)),
    )
    h(
        "skills.trust",
        lambda p: checked(
            lambda: app.skill_trust(str(p["name"]), str(p.get("digest") or ""), p.get("on") is True)
        ),
    )
