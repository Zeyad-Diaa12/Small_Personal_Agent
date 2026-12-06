"""The companion's JSON-RPC methods (ADR-0013 §2): each one a thin call into a service."""

from __future__ import annotations

from pathlib import Path
from threading import RLock
from typing import Any, Protocol

from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.undo import TaskUndo
from spa_core.api.server import EventServer, RpcError
from spa_core.config import Settings, mcp_url_problem
from spa_core.config.settings import APPROVAL_MODES
from spa_core.integrations import cua, cua_tools, local_apps
from spa_core.integrations.mcp import McpManager, server_name_problem
from spa_core.policy import effective_risk, may_always_allow
from spa_core.runtime.llama import LlamaServer
from spa_core.storage import AuditLog, Memory
from spa_core.storage.memory import BROWSERS, PROFILE, STARTER_TASKS
from spa_core.tools.base import RISKS
from spa_core.tools.registry import ToolRegistry


class Services(Protocol):
    """What the handlers need from the application (it is passed in; never imported)."""

    folder: Path  # the data folder
    settings: Settings
    settings_lock: RLock
    settings_revision: str
    agent: Agent
    chats: ChatSession
    task_undo: TaskUndo
    tools: ToolRegistry
    memory: Memory
    audit: AuditLog
    model: LlamaServer
    mcp: McpManager

    def state(self) -> dict[str, Any]: ...

    def apply_settings(self, new: Settings) -> None: ...

    def inference_setup(self, key: str) -> dict[str, Any]: ...

    def start_inference_setup(self, key: str, context: int | None = None) -> dict[str, Any]: ...

    def model_catalog(self) -> dict[str, Any]: ...

    def use_model(self, key: str, context: int | None = None) -> dict[str, Any]: ...

    def set_vision(self, alias: str, on: bool) -> dict[str, Any]: ...

    def cancel_download(self) -> None: ...

    def vision_status(self) -> dict[str, Any]: ...

    def download_projector(self, alias: str) -> dict[str, Any]: ...

    def performance(self) -> dict[str, Any]: ...

    def start_measure(self, by: str = "user") -> dict[str, Any]: ...

    def cancel_measure(self) -> None: ...

    def fetch_gpu_runtime(self) -> dict[str, Any]: ...

    def mcp_secrets(self) -> dict[str, Any]: ...

    def set_mcp_secret(self, server_id: str, kind: str, key: str, value: str) -> None: ...

    def delete_mcp_secret(self, server_id: str, kind: str, key: str) -> None: ...

    def mcp_sign_in(self, server_id: str) -> dict[str, Any]: ...

    def mcp_sign_out(self, server_id: str) -> None: ...

    def restart_model(self) -> None: ...
    def cloud_status(self) -> dict[str, Any]: ...
    def cloud_set_key(self, provider: str, value: str) -> None: ...
    def cloud_delete_key(self, provider: str) -> None: ...
    def cloud_models(self, provider: str) -> dict[str, Any]: ...
    def cloud_sign_in(self) -> dict[str, Any]: ...
    def cloud_sign_out(self) -> dict[str, Any]: ...

    def browser_status(self) -> dict[str, Any]: ...
    def browser_open_window(self) -> dict[str, Any]: ...
    def browser_clear_data(self) -> dict[str, Any]: ...
    def browser_sign_in(self, url: str = "") -> dict[str, Any]: ...
    def stop_browser_jobs(self) -> None: ...
    def skills_list(self) -> dict[str, Any]: ...

    def skill_get(self, name: str) -> dict[str, Any]: ...

    def skill_save(self, text: str, old_name: str | None) -> dict[str, Any]: ...

    def skill_delete(self, name: str) -> None: ...

    def skill_import(self, path: str) -> dict[str, Any]: ...

    def skill_set_enabled(self, name: str, on: bool) -> dict[str, Any]: ...


class RpcHandlers:
    """Maps method names to the application's services. No logic of its own beyond checking
    the parameters the companion sent."""

    def __init__(self, app: Services) -> None:
        self._app = app
        self._chat_lock = RLock()

    def _chat(self, call: Any) -> Any:
        with self._chat_lock:
            return call()

    def register(self, server: EventServer) -> None:
        app, agent, chats, h = self._app, self._app.agent, self._app.chats, server.handle
        h("state.get", lambda p: app.state())
        h("instruction.submit", lambda p: self._chat(lambda: agent.submit(str(p["text"]))))
        h("approval.respond", lambda p: agent.respond(
            str(p["approval_id"]), str(p["answer"]), str(p.get("scope", "once"))))  # fmt: skip
        h("task.pause", lambda p: agent.pause())
        h("task.resume", lambda p: agent.resume())
        h("task.cancel", lambda p: (agent.cancel(), app.stop_browser_jobs())[0])
        h("task.continue", lambda p: agent.continue_task())
        h("agent.stop", lambda p: (agent.stop(), app.stop_browser_jobs())[0])
        h("agent.resume", lambda p: agent.unstop())
        h("chat.clear", lambda p: self._chat(chats.new))  # older companions: same as a new chat
        h("chats.current", lambda p: chats.current())
        h("chats.list", lambda p: chats.list())
        h("chats.new", lambda p: self._chat(chats.new))
        h("chats.open", lambda p: self._chat(lambda: chats.open(str(p["id"]))))
        h("chats.rename", lambda p: chats.rename(str(p["id"]), str(p["title"])))
        h("chats.delete", lambda p: self._chat(lambda: chats.delete(str(p["id"]))))
        h("chats.delete_all", lambda p: {"deleted": self._chat(chats.delete_all)})
        # Undo task, from the task report (ADR-0045): no task starts or chat switches meanwhile.
        h("tasks.undo", lambda p: self._chat(lambda: app.task_undo.undo(str(p["undo_key"]))))
        h("settings.get", lambda p: app.settings.to_dict())
        h("settings.snapshot", lambda p: self.settings_snapshot())
        h("settings.set", self.settings_set)
        h("approvals.set_mode", self.set_approval_mode)
        h("tools.list", lambda p: self.tools_list())
        # Memory (ADR-0036): the user's own edits, from Settings.
        mem = app.memory
        h("memory.list", lambda p: {"notes": mem.all()})
        h("memory.add", lambda p: self._checked(
            lambda: {"id": mem.remember(str(p["text"]), source="you")}))  # fmt: skip
        h("memory.update", lambda p: self._checked(
            lambda: {"updated": mem.update(int(p["id"]), str(p["text"]))}))  # fmt: skip
        h("memory.delete", lambda p: {"deleted": mem.delete(int(p["id"])) is not None})
        h("memory.undo", lambda p: {"undone": mem.undo(str(p["change_id"]))})
        h("memory.forget_everything", lambda p: mem.forget_everything() or {})
        h("profile.get", lambda p: self.profile())
        h("profile.set", lambda p: self._checked(lambda: {
            "value": mem.set_profile(str(p["key"]), str(p.get("value", "")))}))  # fmt: skip
        # Default apps and sites (ADR-0044): the user's edits, from Settings.
        h("defaults.list", lambda p: {"defaults": mem.defaults(),
            "starter": list(STARTER_TASKS), "browsers": BROWSERS})  # fmt: skip
        h("defaults.set", lambda p: self._checked(lambda: mem.set_default(
            str(p["task"]), app=str(p.get("app") or ""), url=str(p.get("url") or ""),
            browser=str(p.get("browser") or ""))))  # fmt: skip
        h("defaults.delete", lambda p: {"deleted": mem.delete_default(str(p["task"]))})
        h("audit.tail", lambda p: {"entries": app.audit.tail(int(p.get("n", 100)))})
        h("model.restart", lambda p: app.restart_model())
        # Cloud models (ADR-0043): keys go in and never come back out; lists and sign-in only
        # when the user presses their buttons.
        h("cloud.status", lambda p: app.cloud_status())
        h("cloud.set_key", lambda p: self._checked(
            lambda: app.cloud_set_key(str(p["provider"]), str(p["value"]))))  # fmt: skip
        h("cloud.delete_key", lambda p: self._checked(
            lambda: app.cloud_delete_key(str(p["provider"]))))  # fmt: skip
        h("cloud.models", lambda p: self._checked(lambda: app.cloud_models(str(p["provider"]))))
        h("cloud.sign_in", lambda p: self._checked(app.cloud_sign_in))
        h("cloud.sign_out", lambda p: self._checked(app.cloud_sign_out))
        h("model.vision", lambda p: app.vision_status())
        # A catalog alias ("model") or, from older companions, a family ("family").
        h("model.setup", lambda p: self._checked(lambda: app.inference_setup(_model_key(p))))
        h("model.setup_start", lambda p: self._checked(
            lambda: app.start_inference_setup(_model_key(p))))  # fmt: skip
        # The Model page (ADR-0033): every model, and switching to one in a single step.
        h("model.catalog", lambda p: app.model_catalog())
        h("model.use", lambda p: self._checked(
            lambda: app.use_model(_model_key(p), _context(p))))  # fmt: skip
        h("model.set_vision", lambda p: self._checked(
            lambda: app.set_vision(str(p["alias"]), p.get("on") is True)))  # fmt: skip
        h("model.download_cancel", lambda p: app.cancel_download())
        h("model.download_projector", lambda p: app.download_projector(str(p["alias"])))
        # Speed on this computer (ADR-0033): measured only when the user asks (or confirmed
        # first-run setup); the GPU runtime downloads only from its button.
        h("model.performance", lambda p: app.performance())
        h("model.measure", lambda p: self._checked(app.start_measure))
        h("model.measure_cancel", lambda p: app.cancel_measure())
        h("model.fetch_gpu_runtime", lambda p: app.fetch_gpu_runtime())
        h("computer.status", lambda p: self.computer_status())
        # MCP keys and sign-in (ADR-0031): values go in, and never come back out.
        h("mcp.secrets", lambda p: app.mcp_secrets())
        h("mcp.set_secret", lambda p: self._checked(lambda: app.set_mcp_secret(
            str(p["server"]), str(p["kind"]), str(p["key"]), str(p["value"]))))  # fmt: skip
        h("mcp.delete_secret", lambda p: self._checked(lambda: app.delete_mcp_secret(
            str(p["server"]), str(p["kind"]), str(p["key"]))))  # fmt: skip
        h("mcp.sign_in", lambda p: self._checked(lambda: app.mcp_sign_in(str(p["server"]))))
        h("mcp.sign_out", lambda p: self._checked(lambda: app.mcp_sign_out(str(p["server"]))))
        # SPA's browser (ADR-0040): the user signs in there; clearing it deletes its profile.
        h("browser.status", lambda p: app.browser_status())
        h("browser.open_window", lambda p: self._checked(app.browser_open_window))
        h("browser.clear_data", lambda p: self._checked(app.browser_clear_data))
        # A plain window, with no automation, for sites that refuse one (ADR-0042 §3).
        h(
            "browser.sign_in",
            lambda p: self._checked(lambda: app.browser_sign_in(str(p.get("url") or ""))),
        )
        # Skills (ADR-0032): only the user changes them, from Settings.
        h("skills.list", lambda p: app.skills_list())
        h("skills.get", lambda p: self._checked(lambda: app.skill_get(str(p["name"]))))
        h("skills.save", lambda p: self._checked(lambda: app.skill_save(
            str(p["text"]), str(p["old_name"]) if p.get("old_name") else None)))  # fmt: skip
        h("skills.delete", lambda p: self._checked(lambda: app.skill_delete(str(p["name"]))))
        h("skills.import", lambda p: self._checked(lambda: app.skill_import(str(p["path"]))))
        h("skills.set_enabled", lambda p: self._checked(lambda: app.skill_set_enabled(
            str(p["name"]), p.get("enabled") is True)))  # fmt: skip

    def profile(self) -> dict[str, Any]:
        """The profile's fields with their labels and limits, so Settings draws them from the
        core's one list (ADR-0036 §1)."""
        values = self._app.memory.profile()
        return {
            "fields": [
                {
                    "key": f.key,
                    "label": f.label,
                    "limit": f.limit,
                    "agent": f.agent,
                    "hint": f.hint,
                    "choices": list(f.choices),
                    "value": values[f.key],
                }
                for f in PROFILE
            ]
        }

    @staticmethod
    def _checked(call: Any) -> Any:
        """Runs ``call``; a refusal the user should read becomes an RPC error."""
        from spa_core.storage.secrets import SecretsUnavailable

        try:
            result = call()
        except (ValueError, OSError, SecretsUnavailable) as exc:
            raise RpcError(-32602, str(exc)) from exc
        return {} if result is None else result

    def tools_list(self) -> dict[str, Any]:
        settings = self._app.settings
        off = set(settings.disabled_tools)
        tools = []
        for t in self._app.tools.all():
            d = t.describe()
            d["enabled"] = t.name not in off
            d["effective_risk"] = effective_risk(t, {}, settings.risk_overrides)
            d["always_allow"] = t.permission_key in settings.always_allow
            tools.append(d)
        return {"tools": tools}

    def settings_snapshot(self) -> dict[str, Any]:
        with self._app.settings_lock:
            return {
                "settings": self._app.settings.to_dict(),
                "revision": self._app.settings_revision,
            }

    def settings_set(self, params: dict[str, Any]) -> dict[str, Any]:
        app = self._app
        with app.settings_lock:
            revision = params.get("revision")
            if revision is not None and revision != app.settings_revision:
                raise RpcError(-32001, "Settings changed in another window. Reload and try again.")
            new = self._validate_settings(params["settings"])
            if revision is None:
                new.approval_mode = app.settings.approval_mode
            app.apply_settings(new)
            if revision is not None:
                return self.settings_snapshot()
            return app.settings.to_dict()

    def _validate_settings(self, values: dict[str, Any]) -> Settings:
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
        by_name = {tool.permission_key: tool for tool in self._app.tools.all()}
        new.always_allow = [
            n for n in new.always_allow
            if n in by_name and may_always_allow(by_name[n], new.risk_overrides)
        ]  # fmt: skip
        return new

    def set_approval_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        """Switch between Manual and Auto approvals (ADR-0027). Only the companion calls this,
        when the user picks a mode; nothing the model says reaches it."""
        mode = params.get("mode")
        if mode not in APPROVAL_MODES:
            raise RpcError(-32602, f"unknown approval mode {mode!r}")
        with self._app.settings_lock:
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


def _model_key(params: dict[str, Any]) -> str:
    return str(params.get("model") or params.get("family") or "qwen")


def _context(params: dict[str, Any]) -> int | None:
    value = params.get("context")
    return value if isinstance(value, int) and not isinstance(value, bool) else None
