"""The application: the composition root that builds every service once and wires them.

Nothing else constructs services; each part gets what it needs through its constructor, so
the layers stay apart (see ``docs/architecture.md``). The core is the single source of truth
for the companion (ADR-0013 §3).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from dataclasses import asdict
from pathlib import Path
from typing import Any

from spa_model import BackendError

from spa_core import __version__
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.skills import SkillBook
from spa_core.agent.undo import TaskUndo
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import ModelSettings, Settings, load_settings, save_settings
from spa_core.config.settings import McpServerSettings, secret_key_problem
from spa_core.integrations import cua, mcp_oauth
from spa_core.integrations.browser import installed
from spa_core.integrations.browser.session import BrowserSession, BrowserUnavailable
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.runtime import benchmark, setup
from spa_core.runtime.chatgpt_auth import SignInFailed
from spa_core.runtime.cloud import CloudModels
from spa_core.runtime.downloads import PAUSED, Downloads, FileSpec, saved_download
from spa_core.runtime.hardware import Hardware, detect
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import (
    CATALOG,
    CONTEXTS,
    PROJECTORS,
    Model,
    catalog,
    find_file,
    model_folders,
    setup_for,
    vision_report,
)
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.storage.secrets import NoSecretStore, SecretStore, open_secret_store
from spa_core.storage.skills import Skill, SkillError, SkillStore
from spa_core.tools import builtin_tools
from spa_core.tools.builtin.browser import browser_tools
from spa_core.tools.builtin.skills import skill_tools
from spa_core.tools.registry import ToolRegistry

SITES_PER_MINUTE = 10  # new sites the user's own browsing may add (ADR-0041 note)


def _name_known_model(settings: Settings) -> None:
    """Give a model file SPA knows its catalog name, which picks its vision projector (a
    file chosen by path used to keep whatever name was there before)."""
    known = Path(settings.model.gguf_path).name.lower()
    match = next((m for m in CATALOG if m.file.lower() == known), None)
    if match is not None:
        settings.model.alias = match.alias


class Application:
    """Owns the settings and every long-lived service: storage, model runtime, MCP, tools,
    the agent and the companion connection."""

    def __init__(self, folder: Path, *, dev: bool = False) -> None:
        self.folder = folder
        self.settings_lock = threading.RLock()
        self.settings_revision = uuid.uuid4().hex
        self._mcp_lock = threading.Lock()
        self._closing = threading.Event()
        self.settings = load_settings()
        _name_known_model(self.settings)
        self.audit = AuditLog(folder / "audit.jsonl")
        self.memory = Memory(folder / "memory.db")
        self.server = EventServer(secrets.token_urlsafe(32), secrets.token_hex(8), dev=dev)
        self.server.on_auth_failure = lambda r: self.audit.write("auth_failed", reason=r)
        self.model = LlamaServer(folder, self._on_llama_status)
        self.downloads = Downloads()
        self.setup_status: dict[str, Any] = {"state": "idle"}
        self._setup_lock = threading.Lock()
        self.measure_status: dict[str, Any] = {"state": "idle"}
        self._measure_lock = threading.Lock()
        self._measure_cancel = threading.Event()
        self.secrets = self._open_secrets(folder)
        self.audit.mask = self.secrets.mask
        # Cloud models the user chose instead of the local one (ADR-0043).
        self.cloud = CloudModels(self.secrets, self.audit)
        self._cloud_signing = threading.Lock()  # one ChatGPT sign-in at a time
        self.mcp = McpManager(self.server.emit, self.secrets)
        self.skills = SkillStore(folder / "skills")
        on = lambda: list(self.settings.enabled_skills)  # noqa: E731
        self._skill_tools = skill_tools(self.skills, on)
        # SPA's own browser window (ADR-0040), in the browser the user chose (ADR-0042); it
        # starts on the first browser tool call.
        self._site_times: list[float] = []
        self.browser = BrowserSession(
            folder / "browser",
            on_user_site=self._add_user_site,
            launches=lambda: installed.launches(self.settings.browser, folder),
        )
        self._browser_tools = browser_tools(
            self.browser,
            lambda: list(self.settings.user_sites),
            lambda: list(self.settings.allowed_folders),
            on_download=lambda entry: self.audit.write("browser_download", **entry),
        )
        self.tools = ToolRegistry(
            builtin_tools(self.memory, lambda: list(self.settings.allowed_folders)),
            # The skill tools only while a skill is on (ADR-0032).
            external=lambda: [
                *self.mcp.tools,
                *(self._skill_tools if on() else []),
                *(self._browser_tools if self.settings.browser_use else []),
            ],
            settings=lambda: self.settings,
        )
        self.chats = ChatSession(
            ChatStore(folder / "chats.db"),
            emit=self.server.emit,
            load_history=lambda history, tainted, private: self.agent.load_history(
                history, tainted, private
            ),
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
            private=lambda: self.agent.private,
        )
        self.agent = Agent(
            # With a cloud model, the agent budgets for it and sends images only if allowed.
            settings=lambda: self.settings.for_agent(),
            backend=self._backend,
            tools=self.tools.enabled,
            audit=self.audit,
            memory=self.memory,
            emit=self._agent_event,
            save_always=self._save_always,
            on_history=self.chats.save_history,
            skills=SkillBook(self.skills, on),
            recall_search=self.chats.recall,  # the open chat only (ADR-0034)
            record_change=self.chats.record_change,  # kept with the open chat (ADR-0045)
        )
        self.task_undo = TaskUndo(
            self.chats, busy=lambda: self.agent.busy, audit=self.audit, emit=self._agent_event,
            note_history=self.agent.add_note,
        )  # fmt: skip
        # A memory change shows in the running task's chat (with Undo) and in Settings.
        self.memory.listener = lambda change: self.agent.announce("memory.changed", change)
        self._move_name_to_profile()
        self.chats.restore()
        RpcHandlers(self).register(self.server)

    def _move_name_to_profile(self) -> None:
        """The old "Your name" setting becomes the profile's name, once (ADR-0036)."""
        name = self.settings.user_name.strip()
        if not name:
            return
        if not self.memory.profile()["name"]:
            with contextlib.suppress(ValueError):
                self.memory.set_profile("name", name)
        if not self.memory.profile()["name"]:
            return  # refused (the secret filter): keep the setting rather than lose the name
        self.settings.user_name = ""
        save_settings(self.settings)

    # ---- state and settings ----------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        """The snapshot the companion starts from (ADR-0013 §3)."""
        return {
            "version": __version__,
            "seq": self.server.seq,
            "agent": self.agent.snapshot(),
            "model": self.model_status(),
            "mcp": self.mcp.status,
            "data_dir": str(self.folder),
        }

    def apply_settings(self, new: Settings) -> None:
        """Save the user's new settings and restart what they affect."""
        with self.settings_lock:
            old = self.settings
            _name_known_model(new)
            previous = {server.id: server for server in old.mcp_servers}
            for server in new.mcp_servers:
                before = previous.get(server.id)
                if before and before.identity() != server.identity():
                    server.trusted_for_auto = False
            save_settings(new)
            self.settings = new
            self.settings_revision = uuid.uuid4().hex
            self.audit.write("settings_changed", by="user", approval_mode=new.approval_mode)
            self._switch_model(old, new)
            for server in new.mcp_servers:
                before = previous.get(server.id)
                if before is None:
                    continue
                if before.identity() != server.identity():
                    self.secrets.delete_prefix(f"mcp/{server.id}/")
                    continue
                for kind, attr in (("env", "env_keys"), ("header", "header_keys")):
                    for key in set(getattr(before, attr)) - set(getattr(server, attr)):
                        self.secrets.delete(f"mcp/{server.id}/{kind}/{key}")
            self._drop_unused_secrets(new)
            if new.mcp_servers != old.mcp_servers or new.computer_use != old.computer_use:
                self._start_mcp()
            # Off, or another browser chosen (ADR-0042): the next use starts the right one.
            if (old.browser_use and not new.browser_use) or old.browser != new.browser:
                threading.Thread(target=self.browser.close, daemon=True).start()
            self.server.emit("settings.changed", {"revision": self.settings_revision})

    # ---- the model: on this computer or in the cloud (ADR-0043) -------------------------------
    def _backend(self) -> Any:
        if self.settings.cloud.provider:
            return self.cloud.backend(self.settings.cloud)
        return self.model.backend

    def model_status(self) -> dict[str, Any]:
        if self.settings.cloud.provider:
            return self.cloud.model_status(self.settings.cloud)
        return dict(self.model.status)

    def _on_llama_status(self, status: dict[str, Any]) -> None:
        # While a cloud model is in use, llama-server is stopped and its status is not shown.
        if not self.settings.cloud.provider:
            self.server.emit("model.status", status)

    def _switch_model(self, old: Settings, new: Settings) -> None:
        """Start, stop or keep llama-server for the user's new choice. Never on its own: only
        the user's settings move between the local model and a cloud one."""
        if new.cloud.provider:
            if not old.cloud.provider:
                self.model.stop()  # frees the memory the local model used
            if new.cloud != old.cloud:
                c = new.cloud
                self.audit.write("cloud_model_chosen", provider=c.provider, model=c.model_name(),
                                 images=bool(c.images.get(c.provider)), by="user")  # fmt: skip
                self.server.emit("model.status", self.model_status())
            return
        if old.cloud.provider:
            self.audit.write("cloud_model_off", provider=old.cloud.provider, by="user")
            self.model.start(new.model)
        elif new.model.server_config() != old.model.server_config():
            self.model.start(new.model)

    def restart_model(self) -> None:
        if not self.settings.cloud.provider:
            self.model.start(self.settings.model)

    def cloud_status(self) -> dict[str, Any]:
        return self.cloud.status(self.settings.cloud)

    def _cloud_changed(self) -> None:
        self.server.emit("cloud.changed", self.cloud_status())
        self.server.emit("model.status", self.model_status())

    def cloud_set_key(self, provider: str, value: str) -> None:
        self.cloud.set_key(provider, value)
        self.audit.write("cloud_key_saved", provider=provider, by="user")
        self._cloud_changed()

    def cloud_delete_key(self, provider: str) -> None:
        self.cloud.delete_key(provider)
        self.audit.write("cloud_key_removed", provider=provider, by="user")
        self._cloud_changed()

    def cloud_models(self, provider: str) -> dict[str, Any]:
        """The models to choose from, fetched when the user asks for the list."""
        try:
            models = self.cloud.models(provider)
        except BackendError as exc:
            raise ValueError(self.secrets.mask(str(exc))[:300]) from exc
        return {"models": models}

    def cloud_sign_in(self) -> dict[str, Any]:
        """Starts the ChatGPT sign-in the user asked for; the result arrives as events."""
        if not self._cloud_signing.acquire(blocking=False):
            return {"started": False}
        emit = self.server.emit
        self.audit.write("cloud_sign_in_started", provider="chatgpt", by="user")

        def run() -> None:
            try:
                emit("cloud.sign_in", {"state": "waiting"})
                account = self.cloud.auth.sign_in(webbrowser.open)
            except (SignInFailed, BackendError) as exc:
                detail = self.secrets.mask(str(exc))[:300]
                self.audit.write("cloud_sign_in_failed", provider="chatgpt", error=detail)
                emit("cloud.sign_in", {"state": "failed", "detail": detail})
                return
            finally:
                self._cloud_signing.release()
            self.audit.write("cloud_signed_in", provider="chatgpt")
            emit("cloud.sign_in", {"state": "done", "account": account})
            self._cloud_changed()

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def cloud_sign_out(self) -> dict[str, Any]:
        revoked = self.cloud.auth.sign_out()
        self.audit.write("cloud_signed_out", provider="chatgpt", revoked=revoked, by="user")
        self._cloud_changed()
        return {"revoked": revoked}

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
        if server.enabled:
            self._start_mcp()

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
        """Secrets of removed servers. A single variable or header the user takes out goes
        through ``delete_mcp_secret``: a key entered but not yet saved in the settings must
        survive other changes, such as switching approval mode."""
        keep = {s.id for s in settings.mcp_servers}
        for server_id in {name.partition("/")[0] for name in self.secrets.names("mcp/")}:
            if server_id not in keep:
                self.secrets.delete_prefix(f"mcp/{server_id}/")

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
        with self.settings_lock:
            data = {**self.settings.to_dict(), "enabled_skills": names}
            self.apply_settings(Settings.from_dict(data))
        self.server.emit("skills.changed", {})

    # ---- vision (ADR-0030) -------------------------------------------------------------------
    def cancel_download(self) -> None:
        self.downloads.cancel()

    def inference_setup(self, key: str) -> dict[str, Any]:
        """What setting up a catalog model (or a family's starter) would download."""
        alias = setup.weight_alias(key)
        model = self.settings.model
        runtime = setup.available_runtime(self.folder, model.llama_server)
        specs = setup.WEIGHTS
        models = self.folder / "models"
        choices = []
        for name, spec in specs.items():
            cached, partial = saved_download(spec, models / spec.local)
            family = next(m.family for m in CATALOG if m.alias == name)
            choices.append({"alias": name, "family": family, "bytes": spec.size,
                            "cached": cached, "partial": partial})  # fmt: skip
        spec = specs[alias]
        runtime_bytes = runtime_partial = 0
        for needed in self._runtimes_to_fetch(runtime is not None):
            runtime_bytes += needed.size
            runtime_partial += saved_download(needed, self.folder / "runtime" / needed.local)[1]
        return {
            "supported": bool(runtime) or setup.supported(),
            "runtime_bytes": runtime_bytes,
            "runtime_partial": runtime_partial,
            "model_bytes": spec.size,
            "model": spec.local,
            "model_source": spec.repo,
            "free_bytes": shutil.disk_usage(self.folder).free,
            "choices": choices,
            "status": self.setup_status,
        }

    def start_inference_setup(self, key: str, context: int | None = None) -> dict[str, Any]:
        """Download what a model still needs (its file, the llama.cpp runtimes), then use it.
        Called after the user pressed a button that names the download and its size."""
        alias = setup.weight_alias(key)
        plan = self.inference_setup(alias)
        if not plan["supported"]:
            raise ValueError("Use an existing llama-server for this platform.")
        with self._setup_lock:
            if self.setup_status["state"] in {"downloading", "verifying", "configuring"}:
                return {"started": False}
            model = self.settings.model
            baseline = model.server_config()
            runtime = setup.available_runtime(self.folder, model.llama_server)
            weight = setup.WEIGHTS[alias]
            entry = next(m for m in CATALOG if m.alias == alias)
            found = find_file(entry, model_folders(model, self.folder))
            target = found or self.folder / "models" / weight.local
            hw = detect()
            chat_memory = context if context in CONTEXTS else 16384
            runtimes = [
                (spec, self.folder / "runtime" / spec.local)
                for spec in self._runtimes_to_fetch(runtime is not None)
            ]
            files = [*runtimes, *([] if found else [(weight, target)])]
            family = entry.family

            def status(state: str, **details: Any) -> None:
                self.setup_status = {"state": state, "alias": alias, "family": family, **details}
                self.server.emit("model.setup_changed", self.setup_status)

            shown: tuple[str, int] | None = None
            last_update = 0.0

            def progress(spec: FileSpec, done: int, total: int) -> None:
                nonlocal shown, last_update
                key = (spec.local, done * 100 // total)
                now = time.monotonic()
                if key != shown or now - last_update >= 1:
                    shown, last_update = key, now
                    status("downloading", file=spec.local, done=done, total=total)

            def verifying(spec: FileSpec) -> None:
                status("verifying", file=spec.local)

            def success() -> None:
                status("configuring")
                binary = runtime
                for spec, archive in runtimes:
                    gpu = spec is setup.RUNTIME_VULKAN
                    dest = (setup.vulkan_folder if gpu else setup.runtime_folder)(self.folder)
                    installed = setup.install_runtime(archive, dest)
                    archive.unlink(missing_ok=True)
                    binary = binary if gpu else installed
                if binary is None:
                    raise ValueError("The llama.cpp runtime is missing. Run setup again.")
                # Until the speed test has run (or if it is skipped): the setup sized from the
                # model file for this computer's GPU, or the CPU (ADR-0033).
                chosen = self._model_settings(entry, target, chat_memory, hw, binary)
                with self.settings_lock:
                    if self._closing.is_set():
                        return
                    if self.settings.model.server_config() != baseline:
                        raise ValueError(
                            "Model settings changed during setup. Select the saved files."
                        )
                    data = self.settings.to_dict()
                    data["model"].update(chosen)
                    data["cloud"]["provider"] = ""  # the user set up a model on this computer
                    self.apply_settings(Settings.from_dict(data))
                self.audit.write("inference_setup_finished", model=alias)
                status("configured")
                # The setup the user confirmed ends with the speed test; it can be skipped.
                with contextlib.suppress(ValueError):
                    self.start_measure(by="setup")

            def failed(error: str) -> None:
                status("paused" if error == PAUSED else "error", detail=error)

            status("downloading")
            if not self.downloads.start_many(files, progress, success, failed, on_verify=verifying):
                status("error", detail="Another download is in progress.")
                return {"started": False}
            self.audit.write(
                "inference_setup_started", sources=[s.url for s, _ in files], by="user"
            )
            return {"started": True}

    # Speed on this computer (ADR-0033) ------------------------------------------------------

    def _runtimes_to_fetch(self, have_cpu: bool) -> list[FileSpec]:
        """The pinned llama.cpp builds first-run setup still needs: the CPU build, unless one
        is there, and the Vulkan build for GPUs, unless the installer or an earlier setup
        brought it."""
        if not setup.supported():
            return []
        needed = [] if have_cpu else [setup.RUNTIME]
        if setup.available_vulkan(self.folder) is None:
            needed.append(setup.RUNTIME_VULKAN)
        return needed

    def _model_settings(
        self, entry: Model, path: Path, context: int, hw: Hardware, runtime: Path | None = None
    ) -> dict[str, Any]:
        """Everything a model needs to run well here, as model settings: its file and name,
        and the runtime, GPU, layers and cache sized from the file (ADR-0033)."""
        current = self.settings.model
        if runtime is not None:  # a runtime setup just installed
            current = dataclasses.replace(current, llama_server=str(runtime))
        sized = setup_for(entry, path, context, hw, current, self.folder)
        return {
            "alias": entry.alias, "gguf_path": str(path), "llama_server": sized.llama_server,
            "device": sized.device, "gpu_layers": sized.gpu_layers,
            "cache_type": sized.cache_type, "context": context,
            "threads": sized.threads or hw.threads_for_model, "external_url": "",
        }  # fmt: skip

    def model_catalog(self) -> dict[str, Any]:
        """The Model page's list: every model SPA knows, where it would run here, and what
        is downloading now."""
        hw = detect()
        runtime = setup.available_runtime(self.folder, self.settings.model.llama_server)
        return {
            "models": catalog(hw, self.settings.model, self.folder),
            # Downloaded with any model the user chooses: llama.cpp builds still missing.
            "extra_bytes": sum(s.size for s in self._runtimes_to_fetch(runtime is not None)),
            "runtime_missing": runtime is None,
            "contexts": list(CONTEXTS),
            "hardware": {**asdict(hw), "tier": hw.tier},
            "gpu_runtime": setup.available_vulkan(self.folder) is not None or not setup.supported(),
            "gpu_runtime_bytes": setup.RUNTIME_VULKAN.size,
            "setup": self.setup_status,
        }

    def use_model(self, key: str, context: int | None = None) -> dict[str, Any]:
        """Switch to a catalog model in one step: sized for this computer, saved and started.
        If its file or the runtime is missing, start that download (the user's button named
        it and its size); the model is used when it finishes."""
        alias = setup.weight_alias(key)
        entry = next(m for m in CATALOG if m.alias == alias)
        current = self.settings.model
        same = Path(current.gguf_path).name.lower() == entry.file.lower()
        chat_memory = context if context in CONTEXTS else (current.context if same else 16384)
        if self.agent.busy:
            raise ValueError("Wait until the current task has finished.")
        if self.measure_status["state"] == "measuring":
            raise ValueError("Wait until the speed test has finished, or skip it.")
        path = find_file(entry, model_folders(current, self.folder))
        if path is None or setup.available_runtime(self.folder, current.llama_server) is None:
            return {"downloading": True, **self.start_inference_setup(alias, chat_memory)}
        chosen = self._model_settings(entry, path, chat_memory, detect())
        with self.settings_lock:
            data = self.settings.to_dict()
            data["model"].update(chosen)
            data["cloud"]["provider"] = ""  # choosing a local model switches back to it
            self.apply_settings(Settings.from_dict(data))
        self.audit.write("model_chosen", model=alias, context=chat_memory, by="user")
        return {"downloading": False, "started": True}

    def set_vision(self, alias: str, on: bool) -> dict[str, Any]:
        """Turn a model's vision on or off right away (ADR-0030); its file must be here."""
        row = next((r for r in vision_report(self.settings.model, None) if r["alias"] == alias),
                   None)  # fmt: skip
        if row is None:
            raise ValueError("SPA does not know this model.")
        if on and not row["have"]:
            raise ValueError("Download the vision file first.")
        with self.settings_lock:
            data = self.settings.to_dict()
            model = data["model"]
            model["vision"] = {**model["vision"], alias: on}
            if on and not model["projectors"].get(alias):
                model["projectors"] = {**model["projectors"], alias: row["path"]}
            self.apply_settings(Settings.from_dict(data))
        return {"on": on}

    def performance(self) -> dict[str, Any]:
        """The stored speed test, whether it still fits this computer and model, and the
        measurement running now, if any."""
        m = self.settings.model
        stored = benchmark.load(self.folder / "performance.json")
        gpu_runtime = setup.available_vulkan(self.folder)
        current = benchmark.fingerprint(detect(), m, gpu_runtime)
        return {
            "measured": stored or None,
            "stale": bool(stored) and stored.get("fingerprint") != current,
            "status": self.measure_status,
            "can_measure": not m.external_url and Path(m.gguf_path).is_file(),
            "gpu_runtime": gpu_runtime is not None or not setup.supported(),
            "gpu_runtime_bytes": setup.RUNTIME_VULKAN.size,
            "min_generate": benchmark.MIN_GENERATE,
        }

    def _measure_set(self, state: str, **details: Any) -> None:
        self.measure_status = {"state": state, **details}
        self.server.emit("model.measure_changed", self.measure_status)

    def start_measure(self, by: str = "user") -> dict[str, Any]:
        """Measure each candidate setup in turn, keep the results and use the fastest. The
        model stops while measuring; the agent cannot work meanwhile."""
        with self._measure_lock:
            if self.measure_status["state"] == "measuring":
                return {"started": False}
            m = self.settings.model
            if self.settings.cloud.provider:
                raise ValueError("The speed test is for the model on this computer. Switch to it "
                                 "first.")  # fmt: skip
            if m.external_url:
                raise ValueError("SPA measures only the model server it starts itself.")
            if not m.gguf_path or not Path(m.gguf_path).is_file():
                raise ValueError("Set up a model first.")
            if self.agent.busy:
                raise ValueError("Wait until the current task has finished.")
            self._measure_cancel.clear()
            self._measure_set("measuring", step="Looking at this computer")
        self.audit.write("speed_test_started", by=by)
        threading.Thread(target=self._measure, args=(m,), daemon=True).start()
        return {"started": True}

    def cancel_measure(self) -> None:
        self._measure_cancel.set()

    def _measure(self, m: ModelSettings) -> None:
        stop = lambda: self._measure_cancel.is_set() or self._closing.is_set()  # noqa: E731
        stopped_model = False
        try:
            # Stop the model first: the GPU's free memory, which sizes each candidate, must not
            # count the model that is running now.
            self.model.stop("measuring", "Paused while SPA measures its speed")
            stopped_model = True
            hw = detect()
            found = benchmark.candidates(m, self.folder, hw)
            if not found:
                self._measure_set("error", detail="No llama-server was found to measure with.")
                return
            results: list[benchmark.Result] = []
            for index, candidate in enumerate(found):
                if stop():
                    break
                self._measure_set("measuring", step=candidate.label, index=index,
                                  total=len(found))  # fmt: skip
                log = self.folder / "speed-test.log"
                results.append(benchmark.measure(candidate, log, cancelled=stop))
            if stop():
                self.audit.write("speed_test_finished", outcome="skipped")
                self._measure_set("skipped")
                return
            chosen = benchmark.best(results)
            record = {
                "fingerprint": benchmark.fingerprint(hw, m, setup.available_vulkan(self.folder)),
                "measured": time.strftime("%Y-%m-%d %H:%M"),
                "model": Path(m.gguf_path).name,
                "context": m.context,
                "chosen": chosen.label if chosen else "",
                "results": [asdict(r) for r in results],
            }
            benchmark.save(self.folder / "performance.json", record)
            with self.settings_lock:
                # Only if the user did not change the model meanwhile.
                if chosen and self.settings.model.server_config() == m.server_config():
                    data = self.settings.to_dict()
                    data["model"].update(benchmark.settings_for(chosen, self.folder))
                    new = Settings.from_dict(data)
                    if new.model.server_config() != self.settings.model.server_config():
                        self.apply_settings(new)
            self.audit.write("speed_test_finished", outcome="done", chosen=record["chosen"])
            self._measure_set("done", chosen=record["chosen"])
        except (OSError, ValueError, RuntimeError) as exc:
            self._measure_set("error", detail=str(exc))
        finally:
            if (
                stopped_model
                and not self._closing.is_set()
                and self.model.status["state"] == "measuring"
                and not self.settings.cloud.provider
            ):
                self.model.start(self.settings.model)

    def fetch_gpu_runtime(self) -> dict[str, Any]:
        """Download the pinned Vulkan build after the user pressed its button."""
        if not setup.supported() or setup.available_vulkan(self.folder) is not None:
            return {"started": False}
        spec = setup.RUNTIME_VULKAN
        archive = self.folder / "runtime" / spec.local
        emit = self.server.emit
        shown = {"pct": -1}

        def progress(done: int, total: int) -> None:
            pct = done * 100 // max(total, 1)
            if pct != shown["pct"]:
                shown["pct"] = pct
                emit("runtime.download", {"state": "downloading", "done": done, "total": total})

        def done(path: Path) -> None:
            setup.install_runtime(path, setup.vulkan_folder(self.folder))
            path.unlink(missing_ok=True)
            self.audit.write("download_finished", file=spec.local, ok=True)
            emit("runtime.download", {"state": "done"})

        def failed(error: str) -> None:
            self.audit.write("download_finished", file=spec.local, ok=False, error=error)
            emit("runtime.download", {"state": "failed", "error": error})

        started = self.downloads.start(spec, archive, progress, done, failed)
        if started:
            self.audit.write("download_started", file=spec.local, source=spec.url, by="user")
        return {"started": started}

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
            with self.settings_lock:
                data = self.settings.to_dict()
                projectors = {**data["model"]["projectors"], alias: str(path)}
                data["model"] = {**data["model"], "projectors": projectors}
                self.apply_settings(Settings.from_dict(data))
            emit("download.finished", {"alias": alias, "file": spec.local, "path": str(path)})

        def failed(error: str) -> None:
            self.audit.write("download_finished", file=spec.local, ok=False, error=error)
            emit("download.failed", {"alias": alias, "file": spec.local, "error": error})

        # Keep downloaded projectors with other SPA-owned model files. The existing model and
        # any projectors the user selected from its directory stay untouched.
        path = self.folder / "models" / "projectors" / spec.local
        started = self.downloads.start(spec, path, progress, done, failed)
        if started:
            self.audit.write("download_started", file=spec.local, source=spec.url, by="user")
        return {"started": started}

    def _agent_event(self, method: str, params: dict[str, Any]) -> None:
        """An agent event: kept with the open chat, then sent to the companion."""
        event = {**params, "event_id": uuid.uuid4().hex}
        if method in ("task.completed", "task.failed", "task.cancelled", "agent.stopped"):
            # Pages loaded from now on were opened by the user (ADR-0040 §2).
            self.browser.task_running = False
        self.chats.record(method, event)
        self.server.emit(method, event)

    def _add_user_site(self, domain: str) -> None:
        """A site the user used themselves in SPA's browser (ADR-0040 §2). At most
        ``SITES_PER_MINUTE`` new ones a minute, so a page hopping through sites can't fill
        the list."""
        with self.settings_lock:
            if domain and domain not in self.settings.user_sites:
                now = time.monotonic()
                self._site_times = [t for t in self._site_times if now - t < 60]
                if len(self._site_times) >= SITES_PER_MINUTE:
                    return
                self._site_times.append(now)
                data = self.settings.to_dict()
                data["user_sites"].append(domain)
                self.apply_settings(Settings.from_dict(data))

    def browser_status(self) -> dict[str, Any]:
        """SPA's browser for the Browser page in Settings (ADR-0040 §7)."""
        running = self.browser.running
        return {
            "running": running,
            "channel": self.browser.channel if running else None,
            "name": self.browser.name if running or self.browser.signing_in else None,
            "signing_in": self.browser.signing_in,
            # The browsers SPA can drive here, for the choice in Settings (ADR-0042).
            "installed": [
                {"id": b, "name": installed.KINDS[b].name} for b in installed.installed()
            ],
            "user_sites": list(self.settings.user_sites),
        }

    def browser_sign_in(self, url: str = "") -> dict[str, Any]:
        """Open the chosen browser as a normal window on SPA's profile, so the user can sign
        in where sites refuse a browser that software controls (ADR-0042 §3)."""
        if not self.settings.browser_use:
            raise ValueError("Turn on browser use first.")
        if self.agent.busy:
            raise ValueError("SPA is using its browser for a task. Try again when it is done.")
        try:
            name = self.browser.sign_in(url.strip())
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        self.audit.write("browser_sign_in", by="user", browser=name)
        return self.browser_status()

    def browser_open_window(self) -> dict[str, Any]:
        """Open SPA's browser so the user can sign in to their sites (ADR-0040 §2)."""
        if not self.settings.browser_use:
            raise ValueError("Turn on browser use first.")
        try:
            self.browser.show()
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        self.audit.write("browser_opened", by="user")
        return self.browser_status()

    def stop_browser_jobs(self) -> None:
        """Cancel or the kill switch: browser actions not yet started never run."""
        self.browser.cancel_pending()

    def browser_clear_data(self) -> dict[str, Any]:
        """Delete SPA's browser profile: its sign-ins, cookies and history. The list of the
        user's sites stays; the user edits it on its own."""
        if self.agent.busy:
            raise ValueError("SPA is using its browser for a task. Try again when it is done.")
        if not self.browser.clear_data(installed.profiles(self.folder)):
            self.audit.write("browser_data_clear_failed", by="user")
            raise ValueError(
                "Some of SPA's browser data is still in use, so not all of it was deleted. "
                "Close SPA's browser window and try again."
            )
        self.audit.write("browser_data_cleared", by="user")
        return {"cleared": True}

    def _save_always(self, tool: str) -> None:
        with self.settings_lock:
            if tool not in self.settings.always_allow:
                data = self.settings.to_dict()
                data["always_allow"].append(tool)
                self.apply_settings(Settings.from_dict(data))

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
                foreground=lambda: self.settings.computer_foreground,
                on_hang=self._restart_computer,
            )
            driver.ensure_private()
        except (cua.CuaUnavailable, OSError, subprocess.SubprocessError) as exc:
            return [], str(exc)[:300]
        self.audit.write("computer_use_started", driver=str(exe), telemetry="disabled")
        return [driver.server()], None

    def _restart_computer(self) -> bool:
        """Computer use hung on a call (a dialog keeps the driver waiting): start a new driver
        process, recorded in the audit log (ADR-0038)."""
        with self._mcp_lock:
            back = self.mcp.restart(cua.SERVER)
        self.audit.write("computer_use_restarted", reason="a call did not answer", ok=back)
        return back

    def _start_mcp(self) -> None:
        def start() -> None:
            with self._mcp_lock:
                if self._closing.is_set():
                    return
                managed, error = self._managed_servers()
                self.mcp.start(self.settings.mcp_servers, managed)
                if error:
                    self.mcp.status[cua.SERVER] = {"state": "error", "detail": error}
                    self.server.emit("mcp.error", {"server": cua.SERVER, "detail": error})

        threading.Thread(target=start, daemon=True).start()

    # ---- life cycle ------------------------------------------------------------------------
    async def run(self, port: int = 0, *, managed: bool = False) -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        if managed:

            def control() -> None:
                for line in sys.stdin:
                    command = line.strip()
                    if command == "quit":
                        break
                    if command == "stop":
                        self.agent.stop()
                        self.stop_browser_jobs()
                loop.call_soon_threadsafe(stop.set)

            threading.Thread(target=control, daemon=True).start()

        port = await self.server.start(port)
        write_connection(self.folder / "connection.json", port, self.server)
        self.audit.write("core_started", port=port, version=__version__)
        print(f"spa-core {__version__} listening on 127.0.0.1:{port}", flush=True)
        self.restart_model()  # not while a cloud model is in use (ADR-0043)
        self._start_mcp()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
        await stop.wait()
        await self.shutdown()

    async def shutdown(self) -> None:
        self._closing.set()
        self.agent.cancel()
        self.downloads.cancel()

        def stop_mcp() -> None:
            with self._mcp_lock:
                self.mcp.stop()

        await asyncio.gather(
            asyncio.to_thread(self.model.stop),
            asyncio.to_thread(stop_mcp),
            asyncio.to_thread(self.browser.close),
        )
        await self.server.close()
        if not self.agent.busy:
            self.memory.close()
        (self.folder / "connection.json").unlink(missing_ok=True)
        self.audit.write("core_stopped")
