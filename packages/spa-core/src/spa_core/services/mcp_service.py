"""MCP lifecycle, secrets, OAuth sign-in, and computer-use management (ADR-0026, ADR-0031)."""

from __future__ import annotations

import subprocess
import threading
import webbrowser
from collections.abc import Callable
from typing import Any

from spa_core.config import Settings
from spa_core.config.settings import McpServerSettings, secret_key_problem
from spa_core.integrations import cua, mcp_oauth
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.storage.audit import AuditLog
from spa_core.storage.secrets import SecretStore


class McpService:
    """Coordinates configured MCP servers, SPA-managed cua-driver, secrets, and OAuth."""

    def __init__(
        self,
        mcp: McpManager,
        get_secrets: Callable[[], SecretStore],
        *,
        get_settings: Callable[[], Settings],
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
        closing: threading.Event,
        on_start: Callable[[], None] | None = None,
    ) -> None:
        self._mcp = mcp
        self._get_secrets = get_secrets
        self._get_settings = get_settings
        self._audit = audit
        self._emit = emit
        self._closing = closing
        self._on_start = on_start
        self._lock = threading.Lock()

    def _trigger_start(self) -> None:
        if self._on_start is not None:
            self._on_start()
        else:
            self.start()

    def _server(self, server_id: str) -> McpServerSettings:
        for s in self._get_settings().mcp_servers:
            if s.id == server_id:
                return s
        raise ValueError("Save this server first.")

    def secrets_summary(self) -> dict[str, Any]:
        """Which keys have a value and which servers are signed in; never the values."""
        out: dict[str, Any] = {}
        secrets = self._get_secrets()
        for s in self._get_settings().mcp_servers:
            names = secrets.names(f"mcp/{s.id}/")
            out[s.id] = {
                "env": [n[4:] for n in names if n.startswith("env/")],
                "header": [n[7:] for n in names if n.startswith("header/")],
                "signed_in": self._mcp.token_storage(s).signed_in(),
            }
        return out

    def set_secret(self, server_id: str, kind: str, key: str, value: str) -> None:
        problem = secret_key_problem(kind, key, value)
        if problem:
            raise ValueError(problem)
        server = self._server(server_id)
        self._get_secrets().set(f"mcp/{server.id}/{kind}/{key}", value)
        self._audit.write("mcp_secret_set", server=server.name, secret=kind, key=key, by="user")
        if server.enabled and key in (server.env_keys if kind == "env" else server.header_keys):
            self._trigger_start()

    def delete_secret(self, server_id: str, kind: str, key: str) -> None:
        server = self._server(server_id)
        self._get_secrets().delete(f"mcp/{server.id}/{kind}/{key}")
        self._audit.write("mcp_secret_deleted", server=server.name, secret=kind, key=key, by="user")
        if server.enabled:
            self._trigger_start()

    def sign_in(self, server_id: str) -> dict[str, Any]:
        """Start OAuth sign-in in the user's browser; progress arrives via ``mcp.sign_in``."""
        server = self._server(server_id)
        self._audit.write("mcp_sign_in_started", server=server.name, host=server.host(), by="user")

        def run() -> None:
            self._emit("mcp.sign_in", {"server": server.name, "state": "waiting"})
            try:
                self._mcp.sign_in(server, webbrowser.open)
            except mcp_oauth.SignInFailed as exc:
                detail = self._get_secrets().mask(str(exc))[:300]
                self._audit.write("mcp_sign_in_failed", server=server.name, error=detail)
                self._emit(
                    "mcp.sign_in", {"server": server.name, "state": "failed", "detail": detail}
                )
                return
            self._audit.write("mcp_signed_in", server=server.name)
            self._emit("mcp.sign_in", {"server": server.name, "state": "done"})
            self._trigger_start()

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def sign_out(self, server_id: str) -> None:
        server = self._server(server_id)
        self._mcp.token_storage(server).sign_out()
        self._audit.write("mcp_signed_out", server=server.name, by="user")
        self._trigger_start()

    def drop_unused_secrets(self, settings: Settings) -> None:
        """Delete secrets belonging to removed MCP servers."""
        secrets = self._get_secrets()
        keep = {s.id for s in settings.mcp_servers}
        for server_id in {name.partition("/")[0] for name in secrets.names("mcp/")}:
            if server_id not in keep:
                secrets.delete_prefix(f"mcp/{server_id}/")

    def reconcile_secrets_on_settings_change(self, old: Settings, new: Settings) -> None:
        """Remove secrets invalidated by identity changes or deleted env/header keys."""
        secrets = self._get_secrets()
        previous = {server.id: server for server in old.mcp_servers}
        for server in new.mcp_servers:
            before = previous.get(server.id)
            if before is None:
                continue
            if before.identity() != server.identity():
                secrets.delete_prefix(f"mcp/{server.id}/")
                continue
            for kind, attr in (("env", "env_keys"), ("header", "header_keys")):
                for key in set(getattr(before, attr)) - set(getattr(server, attr)):
                    secrets.delete(f"mcp/{server.id}/{kind}/{key}")
        self.drop_unused_secrets(new)

    def _managed_servers(self) -> tuple[list[ManagedServer], str | None]:
        """SPA's own managed MCP servers (cua-driver when computer use is enabled)."""
        if not self._get_settings().computer_use:
            return [], None
        exe = cua.find_driver()
        try:
            if exe is None:
                raise cua.CuaUnavailable("cua-driver is not installed.")
            driver = cua.CuaDriver(
                exe,
                vision=lambda: self._get_settings().model.sees_images(),
                local_apps=lambda: self._get_settings().local_apps,
                foreground=lambda: self._get_settings().computer_foreground,
                on_hang=self.restart_computer,
            )
            driver.ensure_private()
        except (cua.CuaUnavailable, OSError, subprocess.SubprocessError) as exc:
            return [], str(exc)[:300]
        self._audit.write("computer_use_started", driver=str(exe), telemetry="disabled")
        return [driver.server()], None

    def restart_computer(self) -> bool:
        """Restart cua-driver when a call hangs on a blocking dialog (ADR-0038)."""
        with self._lock:
            back = self._mcp.restart(cua.SERVER)
        self._audit.write("computer_use_restarted", reason="a call did not answer", ok=back)
        return back

    def start(self) -> None:
        def run() -> None:
            with self._lock:
                if self._closing.is_set():
                    return
                managed, error = self._managed_servers()
                self._mcp.start(self._get_settings().mcp_servers, managed)
                if error:
                    self._mcp.status[cua.SERVER] = {"state": "error", "detail": error}
                    self._emit("mcp.error", {"server": cua.SERVER, "detail": error})

        threading.Thread(target=run, daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._mcp.stop()
