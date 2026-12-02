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
import webbrowser
from pathlib import Path
from typing import Any

from spa_core import __version__
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.skills import SkillBook
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import Settings, load_settings, save_settings
from spa_core.config.settings import McpServerSettings, secret_key_problem
from spa_core.integrations import cua, mcp_oauth
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.runtime.downloads import Downloads
from spa_core.runtime.hardware import detect
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import PROJECTORS, vision_report
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.storage.secrets import NoSecretStore, SecretStore, open_secret_store
from spa_core.storage.skills import Skill, SkillError, SkillStore
from spa_core.tools import builtin_tools
from spa_core.tools.builtin.skills import skill_tools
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
        self.secrets = self._open_secrets(folder)
        self.mcp = McpManager(self.server.emit, self.secrets)
        self.skills = SkillStore(folder / "skills")
        on = lambda: list(self.settings.enabled_skills)  # noqa: E731
        self._skill_tools = skill_tools(self.skills, on)
        self.tools = ToolRegistry(
            builtin_tools(self.memory, lambda: list(self.settings.allowed_folders)),
            # The skill tools only while a skill is on (ADR-0032).
            external=lambda: self.mcp.tools + (self._skill_tools if on() else []),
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
            skills=SkillBook(self.skills, on),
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
        self._drop_unused_secrets(new)
        if new.mcp_servers != old.mcp_servers or new.computer_use != old.computer_use:
            self._start_mcp()
        self.server.emit("settings.changed", {})

    # ---- MCP keys and sign-in (ADR-0031) --------------------------------------------------------
    def _open_secrets(self, folder: Path) -> SecretStore:
        try:
            return open_secret_store(folder)
        except (OSError, ValueError) as exc:
            # An unreadable file (another Windows user's, or damaged): keep it, store nothing.
            self.audit.write("secrets_unreadable", error=type(exc).__name__)
            return NoSecretStore()

    def _server(self, server_id: str) -> McpServerSettings:
        for s in self.settings.mcp_servers:
            if s.id == server_id:
                return s
        raise ValueError("Save this server first.")

    def mcp_secrets(self) -> dict[str, Any]:
        """Which keys have a value and which servers are signed in; never the values."""
        out: dict[str, Any] = {}
        for s in self.settings.mcp_servers:
            names = self.secrets.names(f"mcp/{s.id}/")
            out[s.id] = {
                "env": [n[4:] for n in names if n.startswith("env/")],
                "header": [n[7:] for n in names if n.startswith("header/")],
                "signed_in": self.mcp.token_storage(s).signed_in(),
            }
        return out

    def set_mcp_secret(self, server_id: str, kind: str, key: str, value: str) -> None:
        problem = secret_key_problem(kind, key, value)
        if problem:
            raise ValueError(problem)
        server = self._server(server_id)
        self.secrets.set(f"mcp/{server.id}/{kind}/{key}", value)
        self.audit.write("mcp_secret_set", server=server.name, secret=kind, key=key, by="user")
        if server.enabled and key in (server.env_keys if kind == "env" else server.header_keys):
            self._start_mcp()

    def delete_mcp_secret(self, server_id: str, kind: str, key: str) -> None:
        server = self._server(server_id)
        self.secrets.delete(f"mcp/{server.id}/{kind}/{key}")
        self.audit.write("mcp_secret_deleted", server=server.name, secret=kind, key=key, by="user")

    def mcp_sign_in(self, server_id: str) -> dict[str, Any]:
        """Starts the browser sign-in the user asked for; the result arrives as events."""
        server = self._server(server_id)
        emit = self.server.emit
        self.audit.write("mcp_sign_in_started", server=server.name, host=server.host(), by="user")

        def run() -> None:
            emit("mcp.sign_in", {"server": server.name, "state": "waiting"})
            try:
                self.mcp.sign_in(server, webbrowser.open)
            except mcp_oauth.SignInFailed as exc:
                detail = self.secrets.mask(str(exc))[:300]
                self.audit.write("mcp_sign_in_failed", server=server.name, error=detail)
                emit("mcp.sign_in", {"server": server.name, "state": "failed", "detail": detail})
                return
            self.audit.write("mcp_signed_in", server=server.name)
            emit("mcp.sign_in", {"server": server.name, "state": "done"})
            self._start_mcp()

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def mcp_sign_out(self, server_id: str) -> None:
        server = self._server(server_id)
        self.mcp.token_storage(server).sign_out()
        self.audit.write("mcp_signed_out", server=server.name, by="user")
        self._start_mcp()

    def _drop_unused_secrets(self, settings: Settings) -> None:
        """Secrets of removed servers, and of variables or headers the user took out."""
        keep = {s.id: s for s in settings.mcp_servers}
        for name in self.secrets.names("mcp/"):
            server_id, _, rest = name.partition("/")
            kind, _, key = rest.partition("/")
            s = keep.get(server_id)
            listed = s is not None and (
                kind == "oauth"
                or (kind == "env" and key in s.env_keys)
                or (kind == "header" and key in s.header_keys)
            )
            if not listed:
                self.secrets.delete(f"mcp/{name}")

    # ---- skills (ADR-0032): changed only here, by the user ---------------------------------------
    def skills_list(self) -> dict[str, Any]:
        on = set(self.settings.enabled_skills)
        return {"skills": [{**k.describe(), "enabled": k.name in on} for k in self.skills.list()]}

    def skill_get(self, name: str) -> dict[str, Any]:
        skill = self.skills.get(name)
        if skill is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        return {**skill.describe(), "text": skill.text,
                "enabled": name in self.settings.enabled_skills}  # fmt: skip

    def skill_save(self, text: str, old_name: str | None) -> dict[str, Any]:
        skill = self.skills.save(text, old_name or None)
        on = [n for n in self.settings.enabled_skills if n != old_name]
        was_on = not old_name or old_name in self.settings.enabled_skills
        self.audit.write("skill_saved", skill=skill.name, renamed_from=old_name, by="user")
        self._set_skills([*on, skill.name] if was_on else on)
        return self.skill_get(skill.name)

    def skill_delete(self, name: str) -> None:
        self.skills.delete(name)
        self.audit.write("skill_deleted", skill=name, by="user")
        self._set_skills([n for n in self.settings.enabled_skills if n != name])

    def skill_import(self, path: str) -> dict[str, Any]:
        skill: Skill = self.skills.import_path(Path(path.strip().strip('"')))
        self.audit.write("skill_imported", skill=skill.name, files=len(skill.files), by="user")
        self.server.emit("skills.changed", {})
        return self.skill_get(skill.name)  # imported skills start off

    def skill_set_enabled(self, name: str, on: bool) -> dict[str, Any]:
        if self.skills.get(name) is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        rest = [n for n in self.settings.enabled_skills if n != name]
        self.audit.write("skill_turned_on" if on else "skill_turned_off", skill=name, by="user")
        self._set_skills([*rest, name] if on else rest)
        return {"enabled_skills": list(self.settings.enabled_skills)}

    def _set_skills(self, names: list[str]) -> None:
        data = {**self.settings.to_dict(), "enabled_skills": names}
        self.apply_settings(Settings.from_dict(data))
        self.server.emit("skills.changed", {})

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
