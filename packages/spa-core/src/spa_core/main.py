"""``spa-core``: starts the agent core and the companion connection (ADR-0024 §6)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from spa_core import __version__, hardware
from spa_core.agent import Agent
from spa_core.audit import AuditLog
from spa_core.config import Settings, data_dir, load_settings, save_settings
from spa_core.mcp_client import McpManager
from spa_core.memory import Memory
from spa_core.model import ModelManager
from spa_core.policy import effective_risk
from spa_core.server import EventServer, RpcError
from spa_core.tools import RISKS, Tool, builtin_tools


class Core:
    """Wires the parts together; the single source of truth (ADR-0013 §3)."""

    def __init__(self, folder: Path, *, dev: bool = False) -> None:
        self.folder = folder
        self.settings = load_settings()
        self.audit = AuditLog(folder / "audit.jsonl")
        self.memory = Memory(folder / "memory.db")
        self.server = EventServer(secrets.token_urlsafe(32), secrets.token_hex(8), dev=dev)
        self.server.on_auth_failure = lambda r: self.audit.write("auth_failed", reason=r)
        self.model = ModelManager(folder, lambda s: self.server.emit("model.status", s))
        self.mcp = McpManager(self.server.emit)
        self._builtin = builtin_tools(self.memory, lambda: list(self.settings.allowed_folders))
        self.agent = Agent(
            settings=lambda: self.settings,
            backend=lambda: self.model.backend,
            tools=self.tools,
            audit=self.audit,
            memory=self.memory,
            emit=self.server.emit,
            save_always=self._save_always,
        )
        self._register()

    def tools(self) -> list[Tool]:
        off = set(self.settings.disabled_tools)
        return [t for t in self._builtin + self.mcp.tools if t.name not in off]

    def _save_always(self, tool: str) -> None:
        if tool not in self.settings.always_allow:
            self.settings.always_allow.append(tool)
            save_settings(self.settings)

    # ---- commands from the companion -------------------------------------------------------
    def _register(self) -> None:
        a, h = self.agent, self.server.handle
        h("state.get", lambda p: self.state())
        h("instruction.submit", lambda p: a.submit(str(p["text"])))
        h("approval.respond", lambda p: a.respond(
            str(p["approval_id"]), str(p["answer"]), str(p.get("scope", "once"))))  # fmt: skip
        h("task.pause", lambda p: a.pause())
        h("task.resume", lambda p: a.resume())
        h("task.cancel", lambda p: a.cancel())
        h("agent.stop", lambda p: a.stop())
        h("agent.resume", lambda p: a.unstop())
        h("chat.clear", lambda p: a.clear_history())
        h("settings.get", lambda p: self.settings.to_dict())
        h("settings.set", self._set_settings)
        h("tools.list", lambda p: self._tool_list())
        h("memory.list", lambda p: {"notes": self.memory.all()})
        h("memory.delete", lambda p: {"deleted": self.memory.delete(int(p["id"]))})
        h("audit.tail", lambda p: {"entries": self.audit.tail(int(p.get("n", 100)))})
        h("model.restart", lambda p: self.model.start(self.settings.model))
        h("system.profiles", self._profiles)

    def _profiles(self, params: dict[str, Any]) -> dict[str, Any]:
        family = "gemma" if params.get("family") == "gemma" else "qwen"
        gguf = self.settings.model.gguf_path
        folder = Path(gguf).parent if gguf else None
        return hardware.report(family, folder if folder and folder.is_dir() else None)

    def state(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "seq": self.server.seq,
            "agent": self.agent.snapshot(),
            "model": self.model.status,
            "mcp": self.mcp.status,
            "data_dir": str(self.folder),
        }

    def _tool_list(self) -> dict[str, Any]:
        off = set(self.settings.disabled_tools)
        tools = []
        for t in self._builtin + self.mcp.tools:
            d = t.describe()
            d["enabled"] = t.name not in off
            d["effective_risk"] = effective_risk(t, {}, self.settings.risk_overrides)
            d["always_allow"] = t.name in self.settings.always_allow
            tools.append(d)
        return {"tools": tools}

    def _set_settings(self, params: dict[str, Any]) -> dict[str, Any]:
        new = Settings.from_dict(params["settings"])
        bad = [r for r in new.risk_overrides.values() if r not in RISKS]
        if bad:
            raise RpcError(-32602, f"unknown risk level {bad[0]!r}")
        by_name = {t.name: t for t in self._builtin + self.mcp.tools}
        new.always_allow = [
            n for n in new.always_allow
            if n in by_name and effective_risk(by_name[n], {}, new.risk_overrides) != "destructive"
        ]  # fmt: skip
        old = self.settings
        self.settings = new
        save_settings(new)
        self.audit.write("settings_changed", by="user")
        if new.model != old.model:
            self.model.start(new.model)
        if new.mcp_servers != old.mcp_servers:
            threading.Thread(target=self.mcp.start, args=(new.mcp_servers,), daemon=True).start()
        self.server.emit("settings.changed", {})
        return new.to_dict()

    # ---- life cycle ------------------------------------------------------------------------
    async def run(self, port: int = 0) -> None:
        port = await self.server.start(port)
        _write_connection(self.folder / "connection.json", port, self.server)
        self.audit.write("core_started", port=port, version=__version__)
        print(f"spa-core {__version__} listening on 127.0.0.1:{port}", flush=True)
        self.model.start(self.settings.model)
        threading.Thread(
            target=self.mcp.start, args=(self.settings.mcp_servers,), daemon=True
        ).start()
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


def _write_connection(path: Path, port: int, server: EventServer) -> None:
    """Port and token for the companion, readable only by the current user (ADR-0013 §1)."""
    data = {"port": port, "token": server.token, "session_id": server.session_id,
            "pid": os.getpid(), "schema": "spa.events/1"}  # fmt: skip
    tmp = path.with_suffix(".tmp")
    if sys.platform != "win32":
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
    else:  # files under %LOCALAPPDATA% inherit an ACL limited to the user
        tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spa-core", description="Run the SPA agent core.")
    parser.add_argument("--port", type=int, default=0, help="port (default: a random free one)")
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev origin")
    args = parser.parse_args(argv)
    core = Core(data_dir(), dev=args.dev)
    asyncio.run(core.run(args.port))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
