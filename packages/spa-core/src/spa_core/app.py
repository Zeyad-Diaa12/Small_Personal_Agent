"""The application: the composition root that builds every service once and wires them.

Nothing else constructs services; each part gets what it needs through its constructor, so
the layers stay apart (see ``docs/architecture.md``). The core is the single source of truth
for the companion (ADR-0013 §3).
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import signal
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

from spa_core import __version__
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.learning import LearningCoordinator
from spa_core.agent.skills import SkillBook
from spa_core.agent.undo import TaskUndo
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import ModelSettings, Settings, load_settings, save_settings
from spa_core.integrations.browser import installed
from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.mcp import McpManager
from spa_core.runtime.cloud import CloudModels
from spa_core.runtime.downloads import Downloads
from spa_core.runtime.llama import LlamaServer
from spa_core.services import (
    BrowserService,
    InferenceSetupService,
    LearningService,
    McpService,
    ModelService,
    SkillService,
)
from spa_core.services.model_service import name_known_model
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.storage.secrets import NoSecretStore, SecretStore, open_secret_store
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillStore
from spa_core.tools import builtin_tools
from spa_core.tools.builtin.browser import browser_tools
from spa_core.tools.builtin.skills import skill_tools
from spa_core.tools.registry import ToolRegistry


class Application:
    """Composition root owning settings, storage, domain services, the agent, and RPC."""

    def __init__(self, folder: Path, *, dev: bool = False) -> None:
        self.folder = folder
        self.settings_lock = threading.RLock()
        self.settings_revision = uuid.uuid4().hex
        self._closing = threading.Event()
        self.settings = load_settings()
        name_known_model(self.settings)

        self.audit = AuditLog(folder / "audit.jsonl")
        self.memory = Memory(folder / "memory.db")
        self.server = EventServer(secrets.token_urlsafe(32), secrets.token_hex(8), dev=dev)
        self.server.on_auth_failure = lambda r: self.audit.write("auth_failed", reason=r)
        self.secrets = self._open_secrets(folder)
        self.audit.mask = self.secrets.mask

        self.downloads = Downloads()
        self.cloud = CloudModels(self.secrets, self.audit)
        self.model = LlamaServer(folder, lambda status: self.models.on_llama_status(status))
        self.mcp = McpManager(lambda m, p: self.server.emit(m, p), self.secrets)
        self.skills = SkillStore(folder / "skills")
        self.skill_drafts = SkillDraftStore(folder / "skills")
        on = lambda: list(self.settings.enabled_skills)  # noqa: E731
        self._skill_tools = skill_tools(self.skills, on)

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
            builtin_tools(
                self.memory,
                lambda: list(self.settings.allowed_folders),
                lambda method, params: self.agent.announce(method, params),
                spa_browser=lambda: (
                    installed.KINDS.get(self.settings.browser, installed.KINDS["edge"]).id
                    if self.settings.browser_use
                    else None
                ),
            ),
            external=lambda: [
                *self.mcp.tools,
                *(self._skill_tools if on() else []),
                *(self._browser_tools if self.settings.browser_use else []),
            ],
            settings=lambda: self.settings,
        )
        self.chats = ChatSession(
            ChatStore(folder / "chats.db"),
            emit=lambda m, p: self.server.emit(m, p),
            load_history=lambda history, tainted, private: self.agent.load_history(
                history, tainted, private
            ),
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
            private=lambda: self.agent.private,
        )
        self.learning = LearningCoordinator(
            settings=lambda: self.settings.for_agent(),
            backend=self._backend,
            memory=self.memory,
            skills=self.skills,
            drafts=self.skill_drafts,
            known_tools=lambda: set(self.tools.by_name()),
            mask_secrets=lambda text: self.secrets.mask(text),
            audit=self.audit,
            emit=self._agent_event,
        )
        self.agent = Agent(
            settings=lambda: self.settings.for_agent(),
            backend=self._backend,
            tools=self.tools.enabled,
            audit=self.audit,
            memory=self.memory,
            emit=self._agent_event,
            save_always=self._save_always,
            on_history=self.chats.save_history,
            skills=SkillBook(self.skills, on),
            recall_search=self.chats.recall,
            record_change=self.chats.record_change,
            on_task_starting=self.learning.preempt,
            on_task_finished=self.learning.on_task_finished,
        )
        self.task_undo = TaskUndo(
            self.chats,
            busy=lambda: self.agent.busy,
            audit=self.audit,
            emit=self._agent_event,
            note_history=self.agent.add_note,
        )

        # Domain services (ADR-0025): live accessors keep test monkeypatches transparent.
        emit = lambda m, p: self.server.emit(m, p)  # noqa: E731
        get_settings = lambda: self.settings  # noqa: E731
        self.models = ModelService(
            folder,
            lambda: self.model,
            lambda: self.cloud,
            self.downloads,
            lambda: self.secrets,
            get_settings=get_settings,
            apply_settings=self.apply_settings,
            settings_lock=self.settings_lock,
            audit=self.audit,
            emit=emit,
            agent_busy=lambda: self.agent.busy,
            get_setup_status=lambda: self.setup.setup_status,
            is_measuring=lambda: self.setup.measure_status["state"] == "measuring",
            start_setup=lambda key, ctx: self.start_inference_setup(key, ctx),
        )
        self.setup = InferenceSetupService(
            folder,
            self.model,
            self.downloads,
            get_settings=get_settings,
            apply_settings=self.apply_settings,
            settings_lock=self.settings_lock,
            audit=self.audit,
            emit=emit,
            agent_busy=lambda: self.agent.busy,
            closing=self._closing,
            sized_settings=self.models.sized_settings,
            on_setup_measure=lambda: self.start_measure(by="setup"),
        )
        self.mcp_service = McpService(
            self.mcp,
            lambda: self.secrets,
            get_settings=get_settings,
            audit=self.audit,
            emit=emit,
            closing=self._closing,
            on_start=lambda: self._start_mcp(),
        )
        self.skill_service = SkillService(
            self.skills,
            get_settings=get_settings,
            apply_settings=self.apply_settings,
            settings_lock=self.settings_lock,
            audit=self.audit,
            emit=emit,
        )
        self.browser_service = BrowserService(
            folder,
            self.browser,
            get_settings=get_settings,
            apply_settings=self.apply_settings,
            settings_lock=self.settings_lock,
            agent_busy=lambda: self.agent.busy,
            audit=self.audit,
        )
        self.learning_service = LearningService(
            memory=self.memory,
            skills=self.skills,
            drafts=self.skill_drafts,
            skill_service=self.skill_service,
            coordinator=self.learning,
            get_settings=get_settings,
            audit=self.audit,
            emit=self._agent_event,
        )

        self.memory.listener = lambda change: self.agent.announce("memory.changed", change)
        self._move_name_to_profile()
        self.chats.restore()
        RpcHandlers(self).register(self.server)

    def _open_secrets(self, folder: Path) -> SecretStore:
        try:
            return open_secret_store(folder)
        except (OSError, ValueError) as exc:
            self.audit.write("secrets_unreadable", error=type(exc).__name__)
            return NoSecretStore()

    def _move_name_to_profile(self) -> None:
        """The old "Your name" setting becomes the profile's name, once (ADR-0036)."""
        name = self.settings.user_name.strip()
        if not name:
            return
        if not self.memory.profile()["name"]:
            with contextlib.suppress(ValueError):
                self.memory.set_profile("name", name)
        if not self.memory.profile()["name"]:
            return
        self.settings.user_name = ""
        save_settings(self.settings)

    # ---- state, settings, and events --------------------------------------------------------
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
            name_known_model(new)
            previous = {server.id: server for server in old.mcp_servers}
            for server in new.mcp_servers:
                before = previous.get(server.id)
                if before and before.identity() != server.identity():
                    server.trusted_for_auto = False
            save_settings(new)
            self.settings = new
            self.settings_revision = uuid.uuid4().hex
            self.audit.write("settings_changed", by="user", approval_mode=new.approval_mode)
            self.models.switch_model(old, new)
            self.mcp_service.reconcile_secrets_on_settings_change(old, new)
            if new.mcp_servers != old.mcp_servers or new.computer_use != old.computer_use:
                self._start_mcp()
            if (old.browser_use and not new.browser_use) or old.browser != new.browser:
                threading.Thread(target=self.browser.close, daemon=True).start()
            self.server.emit("settings.changed", {"revision": self.settings_revision})

    def _agent_event(self, method: str, params: dict[str, Any]) -> None:
        """Keep agent events with the open chat and emit them to the companion."""
        event = {**params, "event_id": uuid.uuid4().hex}
        if method in ("task.completed", "task.failed", "task.cancelled", "agent.stopped"):
            self.browser.task_running = False
        self.chats.record(method, event)
        self.server.emit(method, event)

    def _save_always(self, tool: str) -> None:
        with self.settings_lock:
            if tool not in self.settings.always_allow:
                data = self.settings.to_dict()
                data["always_allow"].append(tool)
                self.apply_settings(Settings.from_dict(data))

    # ---- thin service delegations (keep RPC and test callers simple) ------------------------
    def _backend(self) -> Any:
        return self.models.backend()

    def model_status(self) -> dict[str, Any]:
        return self.models.status()

    def restart_model(self) -> None:
        self.models.restart()

    def cloud_status(self) -> dict[str, Any]:
        return self.models.cloud_status()

    def cloud_set_key(self, provider: str, value: str) -> None:
        self.models.cloud_set_key(provider, value)

    def cloud_delete_key(self, provider: str) -> None:
        self.models.cloud_delete_key(provider)

    def cloud_models(self, provider: str) -> dict[str, Any]:
        return self.models.cloud_models(provider)

    def cloud_sign_in(self) -> dict[str, Any]:
        return self.models.cloud_sign_in()

    def cloud_sign_out(self) -> dict[str, Any]:
        return self.models.cloud_sign_out()

    def model_catalog(self) -> dict[str, Any]:
        return self.models.catalog()

    def use_model(self, key: str, context: int | None = None) -> dict[str, Any]:
        return self.models.use_model(key, context)

    def set_vision(self, alias: str, on: bool) -> dict[str, Any]:
        return self.models.set_vision(alias, on)

    def vision_status(self) -> dict[str, Any]:
        return self.models.vision_status()

    def download_projector(self, alias: str) -> dict[str, Any]:
        return self.models.download_projector(alias)

    @property
    def setup_status(self) -> dict[str, Any]:
        return self.setup.setup_status

    @property
    def measure_status(self) -> dict[str, Any]:
        return self.setup.measure_status

    def cancel_download(self) -> None:
        self.setup.cancel_download()

    def inference_setup(self, key: str) -> dict[str, Any]:
        return self.setup.plan(key)

    def start_inference_setup(self, key: str, context: int | None = None) -> dict[str, Any]:
        return self.setup.start_setup(key, context)

    def performance(self) -> dict[str, Any]:
        return self.setup.performance()

    def start_measure(self, by: str = "user") -> dict[str, Any]:
        return self.setup.start_measure(by=by)

    def cancel_measure(self) -> None:
        self.setup.cancel_measure()

    def _measure(self, m: ModelSettings) -> None:
        self.setup.run_measure(m)

    def fetch_gpu_runtime(self) -> dict[str, Any]:
        return self.setup.fetch_gpu_runtime()

    def mcp_secrets(self) -> dict[str, Any]:
        return self.mcp_service.secrets_summary()

    def set_mcp_secret(self, server_id: str, kind: str, key: str, value: str) -> None:
        self.mcp_service.set_secret(server_id, kind, key, value)

    def delete_mcp_secret(self, server_id: str, kind: str, key: str) -> None:
        self.mcp_service.delete_secret(server_id, kind, key)

    def mcp_sign_in(self, server_id: str) -> dict[str, Any]:
        return self.mcp_service.sign_in(server_id)

    def mcp_sign_out(self, server_id: str) -> None:
        self.mcp_service.sign_out(server_id)

    def _start_mcp(self) -> None:
        self.mcp_service.start()

    def skills_list(self) -> dict[str, Any]:
        return self.skill_service.list()

    def skill_get(self, name: str) -> dict[str, Any]:
        return self.skill_service.get(name)

    def skill_save(self, text: str, old_name: str | None) -> dict[str, Any]:
        return self.skill_service.save(text, old_name)

    def skill_delete(self, name: str) -> None:
        self.skill_service.delete(name)

    def skill_import(self, path: str) -> dict[str, Any]:
        return self.skill_service.import_path(path)

    def skill_set_enabled(self, name: str, on: bool) -> dict[str, Any]:
        return self.skill_service.set_enabled(name, on)

    def _add_user_site(self, domain: str) -> None:
        self.browser_service.add_user_site(domain)

    def browser_status(self) -> dict[str, Any]:
        return self.browser_service.status()

    def browser_sign_in(self, url: str = "") -> dict[str, Any]:
        return self.browser_service.sign_in(url)

    def task_sign_in_window(self) -> dict[str, Any]:
        """Open the page a waiting task stopped at in a normal window; the task goes on when
        the user closes it (ADR-0050)."""
        url = self.agent.sign_in_window_url()
        return self.browser_service.sign_in_for_task(url, on_closed=self.agent.continue_task)

    def browser_sites(self) -> dict[str, Any]:
        return self.browser_service.sites()

    def browser_sign_out(self, site: str) -> dict[str, Any]:
        return self.browser_service.sign_out(site)

    def browser_open_window(self) -> dict[str, Any]:
        return self.browser_service.open_window()

    def stop_browser_jobs(self) -> None:
        self.browser_service.stop_jobs()

    def browser_clear_data(self) -> dict[str, Any]:
        return self.browser_service.clear_data()

    def learning_status(self) -> dict[str, Any]:
        return self.learning_service.status()

    def learning_episodes(self) -> dict[str, Any]:
        return self.learning_service.list_episodes()

    def learning_delete_episode(self, episode_id: int) -> dict[str, Any]:
        return self.learning_service.delete_episode(episode_id)

    def learning_suggestions(self) -> dict[str, Any]:
        return self.learning_service.list_suggestions()

    def learning_approve_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        return self.learning_service.approve_suggestion(suggestion_id)

    def learning_dismiss_suggestion(self, suggestion_id: str) -> dict[str, Any]:
        return self.learning_service.dismiss_suggestion(suggestion_id)

    def learning_drafts(self) -> dict[str, Any]:
        return self.learning_service.list_drafts()

    def learning_approve_draft(self, draft_id: str, enable: bool = True) -> dict[str, Any]:
        return self.learning_service.approve_draft(draft_id, enable=enable)

    def learning_dismiss_draft(self, draft_id: str) -> dict[str, Any]:
        return self.learning_service.dismiss_draft(draft_id)

    def learning_skill_history(self, name: str) -> dict[str, Any]:
        return self.learning_service.skill_history(name)

    def learning_revert_skill(self, name: str, version: str | None = None) -> dict[str, Any]:
        return self.learning_service.revert_skill(name, version)

    def learning_skill_stats(self) -> dict[str, Any]:
        return self.learning_service.skill_stats()

    def learning_save_task_as_skill(self, task_id: str | None = None) -> dict[str, Any]:
        return self.learning_service.save_task_as_skill(task_id)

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
        self.restart_model()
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
        self.learning.stop()
        self.agent.cancel()
        self.downloads.cancel()
        await asyncio.gather(
            asyncio.to_thread(self.learning.wait_idle, 2.0),
            asyncio.to_thread(self.model.stop),
            asyncio.to_thread(self.mcp_service.stop),
            asyncio.to_thread(self.browser.close),
        )
        await self.server.close()
        if not self.agent.busy:
            self.memory.close()
        (self.folder / "connection.json").unlink(missing_ok=True)
        self.audit.write("core_stopped")
