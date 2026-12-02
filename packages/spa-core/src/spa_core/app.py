"""The application: the composition root that builds every service once and wires them.

Nothing else constructs services; each part gets what it needs through its constructor, so
the layers stay apart (see ``docs/architecture.md``). The core is the single source of truth
for the companion (ADR-0013 §3).
"""

from __future__ import annotations

import asyncio
import secrets
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any

from spa_core import __version__
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import Settings, load_settings, save_settings
from spa_core.integrations import cua
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.runtime.downloads import Downloads
from spa_core.runtime.hardware import detect
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import PROJECTORS, vision_report
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.tools import builtin_tools
from spa_core.tools.registry import ToolRegistry


class Application:
    """Owns the settings and every long-lived service: storage, model runtime, MCP, tools,
    the agent and the companion connection."""

    def __init__(self, folder: Path, *, dev: bool = False) -> None:
        self.folder = folder
        self.settings = load_settings()
        self.audit = AuditLog(folder / "audit.jsonl")
        self.memory = Memory(folder / "memory.db")
        self.server = EventServer(secrets.token_urlsafe(32), secrets.token_hex(8), dev=dev)
        self.server.on_auth_failure = lambda r: self.audit.write("auth_failed", reason=r)
        self.model = LlamaServer(folder, lambda s: self.server.emit("model.status", s))
        self.downloads = Downloads()
        self.mcp = McpManager(self.server.emit)
        self.tools = ToolRegistry(
            builtin_tools(self.memory, lambda: list(self.settings.allowed_folders)),
            external=lambda: self.mcp.tools,
            settings=lambda: self.settings,
        )
        self.chats = ChatSession(
            ChatStore(folder / "chats.db"),
            emit=self.server.emit,
            load_history=lambda history, tainted: self.agent.load_history(history, tainted),
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
        )
        self.agent = Agent(
            settings=lambda: self.settings,
            backend=lambda: self.model.backend,
            tools=self.tools.enabled,
            audit=self.audit,
            memory=self.memory,
            emit=self._agent_event,
            save_always=self._save_always,
            on_history=self.chats.save_history,
        )
        self.chats.restore()
        RpcHandlers(self).register(self.server)

    # ---- state and settings ----------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        """The snapshot the companion starts from (ADR-0013 §3)."""
        return {
            "version": __version__,
            "seq": self.server.seq,
            "agent": self.agent.snapshot(),
            "model": self.model.status,
            "mcp": self.mcp.status,
            "data_dir": str(self.folder),
        }

    def apply_settings(self, new: Settings) -> None:
        """Save the user's new settings and restart what they affect."""
        old = self.settings
        self.settings = new
        save_settings(new)
        self.audit.write("settings_changed", by="user", approval_mode=new.approval_mode)
        if new.model.server_config() != old.model.server_config():
            self.model.start(new.model)
        if new.mcp_servers != old.mcp_servers or new.computer_use != old.computer_use:
            self._start_mcp()
        self.server.emit("settings.changed", {})

    # ---- vision (ADR-0030) -------------------------------------------------------------------
    def vision_status(self) -> dict[str, Any]:
        """What the Model page shows about seeing screenshots, model by model."""
        return {
            "ready": self.settings.model.sees_images(),
            "models": vision_report(self.settings.model, detect()),
            "download": self.downloads.current(),
        }

    def download_projector(self, alias: str) -> dict[str, Any]:
        """Fetch a model's vision projector, after the user pressed its Download button."""
        spec = PROJECTORS.get(alias)
        folder = self.settings.model.model_folder()
        if spec is None or folder is None:
            raise ValueError("SPA knows no vision projector for this model, or its folder.")
        emit = self.server.emit
        shown = {"pct": -1}

        def progress(done: int, total: int) -> None:
            pct = done * 100 // max(total, 1)
            if pct != shown["pct"]:
                shown["pct"] = pct
                emit(
                    "download.progress",
                    {"alias": alias, "file": spec.local, "done": done, "total": total},
                )

        def done(path: Path) -> None:
            self.audit.write("download_finished", file=spec.local, ok=True)
            data = self.settings.to_dict()
            projectors = {**data["model"]["projectors"], alias: str(path)}
            data["model"] = {**data["model"], "projectors": projectors}
            self.apply_settings(Settings.from_dict(data))
            emit("download.finished", {"alias": alias, "file": spec.local, "path": str(path)})

        def failed(error: str) -> None:
            self.audit.write("download_finished", file=spec.local, ok=False, error=error)
            emit("download.failed", {"alias": alias, "file": spec.local, "error": error})

        started = self.downloads.start(spec, folder / spec.local, progress, done, failed)
        if started:
            self.audit.write("download_started", file=spec.local, source=spec.url, by="user")
        return {"started": started}

    def _agent_event(self, method: str, params: dict[str, Any]) -> None:
        """An agent event: kept with the open chat, then sent to the companion."""
        self.chats.record(method, params)
        self.server.emit(method, params)

    def _save_always(self, tool: str) -> None:
        if tool not in self.settings.always_allow:
            self.settings.always_allow.append(tool)
            save_settings(self.settings)

    def _managed_servers(self) -> tuple[list[ManagedServer], str | None]:
        """SPA's own MCP servers (computer use, when the user turned it on), or why not."""
        if not self.settings.computer_use:
            return [], None
        exe = cua.find_driver()
        try:
            if exe is None:
                raise cua.CuaUnavailable("cua-driver is not installed.")
            driver = cua.CuaDriver(
                exe,
                vision=lambda: self.settings.model.sees_images(),
                local_apps=lambda: self.settings.local_apps,
            )
            driver.ensure_private()
        except (cua.CuaUnavailable, OSError, subprocess.SubprocessError) as exc:
            return [], str(exc)[:300]
        self.audit.write("computer_use_started", driver=str(exe), telemetry="disabled")
        return [driver.server()], None

    def _start_mcp(self) -> None:
        def start() -> None:
            managed, error = self._managed_servers()
            self.mcp.start(self.settings.mcp_servers, managed)
            if error:  # after start(), which clears the old status
                self.mcp.status[cua.SERVER] = {"state": "error", "detail": error}
                self.server.emit("mcp.error", {"server": cua.SERVER, "detail": error})

        threading.Thread(target=start, daemon=True).start()

    # ---- life cycle ------------------------------------------------------------------------
    async def run(self, port: int = 0) -> None:
        port = await self.server.start(port)
        write_connection(self.folder / "connection.json", port, self.server)
        self.audit.write("core_started", port=port, version=__version__)
        print(f"spa-core {__version__} listening on 127.0.0.1:{port}", flush=True)
        self.model.start(self.settings.model)
        self._start_mcp()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
        await stop.wait()
        await self.shutdown()

    async def shutdown(self) -> None:
        self.agent.cancel()
        await asyncio.to_thread(self.model.stop)
        await asyncio.to_thread(self.mcp.stop)
        await self.server.close()
        (self.folder / "connection.json").unlink(missing_ok=True)
        self.audit.write("core_stopped")
