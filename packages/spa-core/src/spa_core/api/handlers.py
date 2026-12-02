"""The companion's JSON-RPC methods (ADR-0013 §2): each one a thin call into a service."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.api.server import EventServer, RpcError
from spa_core.config import Settings
from spa_core.config.settings import APPROVAL_MODES
from spa_core.integrations import cua, cua_tools, local_apps
from spa_core.integrations.mcp import McpManager
from spa_core.policy import effective_risk, may_always_allow
from spa_core.runtime import profiles
from spa_core.runtime.llama import LlamaServer
from spa_core.storage import AuditLog, Memory
from spa_core.tools.base import RISKS
from spa_core.tools.registry import ToolRegistry


class Services(Protocol):
    """What the handlers need from the application (it is passed in; never imported)."""

    settings: Settings
    agent: Agent
    chats: ChatSession
    tools: ToolRegistry
    memory: Memory
    audit: AuditLog
    model: LlamaServer
    mcp: McpManager

    def state(self) -> dict[str, Any]: ...

    def apply_settings(self, new: Settings) -> None: ...

    def vision_status(self) -> dict[str, Any]: ...

    def download_projector(self, alias: str) -> dict[str, Any]: ...


class RpcHandlers:
    """Maps method names to the application's services. No logic of its own beyond checking
    the parameters the companion sent."""

    def __init__(self, app: Services) -> None:
        self._app = app

    def register(self, server: EventServer) -> None:
        app, agent, chats, h = self._app, self._app.agent, self._app.chats, server.handle
        h("state.get", lambda p: app.state())
        h("instruction.submit", lambda p: agent.submit(str(p["text"])))
        h("approval.respond", lambda p: agent.respond(
            str(p["approval_id"]), str(p["answer"]), str(p.get("scope", "once"))))  # fmt: skip
        h("task.pause", lambda p: agent.pause())
        h("task.resume", lambda p: agent.resume())
        h("task.cancel", lambda p: agent.cancel())
        h("agent.stop", lambda p: agent.stop())
        h("agent.resume", lambda p: agent.unstop())
        h("chat.clear", lambda p: chats.new())  # older companions: same as a new chat
        h("chats.current", lambda p: chats.current())
        h("chats.list", lambda p: chats.list())
        h("chats.new", lambda p: chats.new())
        h("chats.open", lambda p: chats.open(str(p["id"])))
        h("chats.rename", lambda p: chats.rename(str(p["id"]), str(p["title"])))
        h("chats.delete", lambda p: chats.delete(str(p["id"])))
        h("chats.delete_all", lambda p: {"deleted": chats.delete_all()})
        h("settings.get", lambda p: app.settings.to_dict())
        h("settings.set", self.settings_set)
        h("approvals.set_mode", self.set_approval_mode)
        h("tools.list", lambda p: self.tools_list())
        h("memory.list", lambda p: {"notes": app.memory.all()})
        h("memory.delete", lambda p: {"deleted": app.memory.delete(int(p["id"]))})
        h("audit.tail", lambda p: {"entries": app.audit.tail(int(p.get("n", 100)))})
        h("model.restart", lambda p: app.model.start(app.settings.model))
        h("model.vision", lambda p: app.vision_status())
        h("model.download_projector", lambda p: app.download_projector(str(p["alias"])))
        h("system.profiles", self.system_profiles)
        h("computer.status", lambda p: self.computer_status())

    def tools_list(self) -> dict[str, Any]:
        settings = self._app.settings
        off = set(settings.disabled_tools)
        tools = []
        for t in self._app.tools.all():
            d = t.describe()
            d["enabled"] = t.name not in off
            d["effective_risk"] = effective_risk(t, {}, settings.risk_overrides)
            d["always_allow"] = t.name in settings.always_allow
            tools.append(d)
        return {"tools": tools}

    def settings_set(self, params: dict[str, Any]) -> dict[str, Any]:
        new = Settings.from_dict(params["settings"])
        bad = [r for r in new.risk_overrides.values() if r not in RISKS]
        if bad:
            raise RpcError(-32602, f"unknown risk level {bad[0]!r}")
        by_name = self._app.tools.by_name()
        new.always_allow = [
            n for n in new.always_allow
            if n in by_name and may_always_allow(by_name[n], new.risk_overrides)
        ]  # fmt: skip
        self._app.apply_settings(new)
        return new.to_dict()

    def set_approval_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        """Switch between Manual and Auto approvals (ADR-0027). Only the companion calls this,
        when the user picks a mode; nothing the model says reaches it."""
        mode = params.get("mode")
        if mode not in APPROVAL_MODES:
            raise RpcError(-32602, f"unknown approval mode {mode!r}")
        new = Settings.from_dict({**self._app.settings.to_dict(), "approval_mode": mode})
        self._app.apply_settings(new)
        return {"mode": mode}

    def computer_status(self) -> dict[str, Any]:
        """Install state, version and telemetry of cua-driver, and whether SPA is using it."""
        state = self._app.mcp.status.get(cua.SERVER, {"state": "off"})
        tools = [t for t in self._app.tools.by_name().values() if t.source == cua.SERVER]
        return {
            **cua.status(),
            "enabled": self._app.settings.computer_use,
            "connection": state,
            "offered": len(tools),
            "core": sorted(t.name.split("__", 1)[-1] for t in tools if not t.deferred),
            "held_back": cua_tools.HELD_BACK,
            "local_apps": sorted(local_apps.LOCAL_APPS),
        }

    def system_profiles(self, params: dict[str, Any]) -> dict[str, Any]:
        family = "gemma" if params.get("family") == "gemma" else "qwen"
        gguf = self._app.settings.model.gguf_path
        folder = Path(gguf).parent if gguf else None
        vision = params.get("vision")  # the page's unsaved choices, so the setups update live
        chosen = (
            {str(k): v is True for k, v in vision.items()}
            if isinstance(vision, dict)
            else self._app.settings.model.vision
        )
        return profiles.report(family, folder if folder and folder.is_dir() else None, chosen)
