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
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from spa_core import __version__
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.agent.effort import EffortProfile
from spa_core.agent.learning import LearningCoordinator
from spa_core.agent.proactive import ProactiveRunner
from spa_core.agent.reflex import ReflexCompiler, SlashCommands, Step, run_steps
from spa_core.agent.skills import SkillBook
from spa_core.agent.state import TaskRun
from spa_core.agent.undo import TaskUndo
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import ModelSettings, Settings, load_settings, save_settings
from spa_core.integrations.browser import installed
from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.mcp import McpManager
from spa_core.integrations.win32_system import power_status
from spa_core.policy import Decision, Grants, decide
from spa_core.runtime.cloud import CloudModels
from spa_core.runtime.downloads import Downloads
from spa_core.runtime.lifecycle import LeasedBackend, ModelLifecycle
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import effort_of
from spa_core.runtime.resources import resource_snapshot
from spa_core.services import (
    BrowserService,
    InferenceSetupService,
    LearningService,
    McpService,
    ModelService,
    SkillService,
)
from spa_core.services.model_service import name_known_model
from spa_core.services.watch_service import WatchService
from spa_core.shared.paths import is_inside
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.storage.secrets import NoSecretStore, SecretStore, open_secret_store
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillStore
from spa_core.storage.watches import WatchStore
from spa_core.tools import builtin_tools
from spa_core.tools.base import Tool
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
        # ADR-0058: the local model parks when idle; one arbiter orders who may use it.
        self.lifecycle = ModelLifecycle(
            self.model, idle_unload_minutes=self.settings.idle_unload_minutes
        )
        self.arbiter = self.lifecycle.arbiter
        self._leased = LeasedBackend(
            self._backend, self.arbiter, cancelled=lambda: self.agent.cancel_requested
        )
        self._hold_lock = threading.Lock()
        self._task_hold: AbstractContextManager[None] | None = None
        self._started = False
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
            arbiter=self.arbiter,
            on_routine_candidate=self._on_routine_candidate,
        )
        # ADR-0061: repeated runs of one skill compile into reflexes the user can turn on.
        self.reflexes = ReflexCompiler(
            folder / "reflexes.json",
            enabled_skills=lambda: list(self.settings.enabled_skills),
            audit=self.audit,
        )
        self.agent = Agent(
            settings=lambda: self.settings.for_agent(),
            backend=self._agent_backend,
            tools=lambda: self.reflexes.recorder.wrap(self.tools.enabled()),
            audit=self.audit,
            memory=self.memory,
            emit=self._agent_event,
            save_always=self._save_always,
            on_history=self.chats.save_history,
            skills=SkillBook(self.skills, on),
            recall_search=self.chats.recall,
            record_change=self.chats.record_change,
            on_task_starting=self._task_starting,
            on_task_finished=self._task_finished,
            effort_profile=self._effort_profile,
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

        # ADR-0060: proactive watches; nothing runs while proactivity is off (the default).
        self.watch_store = WatchStore(folder / "watches.db")
        self.proactive = ProactiveRunner(
            store=self.watch_store,
            chats=self.chats,
            arbiter=self.arbiter,
            backend=lambda: self.model.backend,
            local_model_ready=self._local_model_ready,
            on_battery=lambda: power_status().on_battery,
            tools=self.tools.enabled,
            settings=get_settings,
            audit=self.audit,
            emit=emit,
            agent_busy=lambda: self.agent.busy,
            mask=lambda text: self.secrets.mask(text),
        )
        self.watches = WatchService(
            self.watch_store,
            settings=get_settings,
            emit=emit,
            audit=self.audit,
            agent_busy=lambda: self.agent.busy,
            find_tool=self._find_mcp_tool,
            mask=lambda text: self.secrets.mask(text),
            profile_values=self._profile_values,
            digest=self.proactive.digest,
            on_item=lambda watch, item: self.proactive.act(watch, item),
        )
        self.slash = SlashCommands(
            {
                "undo": self._slash_undo,
                "sleep": self._slash_sleep,
                "watches_pause": self._slash_watches_pause,
                "watches_resume": self._slash_watches_resume,
            }
        )
        self._reflex_lock = threading.Lock()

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
        watches = self.watches.summary()
        return {
            "version": __version__,
            "seq": self.server.seq,
            "agent": self.agent.snapshot(),
            "model": self.model_status(),
            "mcp": self.mcp.status,
            "watches": {"active": watches["active"], "paused": watches["paused"]},
            "proactive": {"unread_count": watches["unread_count"]},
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
            if old.idle_unload_minutes != new.idle_unload_minutes:
                self.lifecycle.set_idle_minutes(new.idle_unload_minutes)
            if self._started and old.proactivity_level != new.proactivity_level:
                self.watches.reconcile()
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

    # ---- the model's standby, effort and the inference slot (ADR-0056, ADR-0058) ------------
    def _agent_backend(self) -> Any:
        """The agent's backend: a cloud model as it is; the local one behind the arbiter, so a
        task wakes a parked model and standby never parks it mid-request."""
        if self.settings.cloud.provider:
            return self._backend()
        if self._backend() is None and self.model.status.get("state") not in (
            "standby", "starting", "warming",
        ):  # fmt: skip
            return None
        return self._leased

    def _local_model_ready(self) -> bool:
        return not self.settings.cloud.provider and self.model.status.get("state") == "ready"

    def _effort_profile(self) -> EffortProfile | None:
        if self.settings.cloud.provider:
            return None
        return EffortProfile.from_data(effort_of(self.settings.model.alias or ""))

    def _task_starting(self) -> None:
        self.learning.preempt()
        self.reflexes.task_starting()
        with self._hold_lock:
            if self._task_hold is None:
                hold = self.arbiter.hold()
                hold.__enter__()
                self._task_hold = hold

    def _task_finished(self, run: TaskRun) -> None:
        with self._hold_lock:
            hold, self._task_hold = self._task_hold, None
        if hold is not None:
            hold.__exit__(None, None, None)
        self.learning.on_task_finished(run)
        try:
            compiled = self.reflexes.observe(run)
        except (OSError, ValueError) as exc:
            self.audit.write("reflex_observe_failed", error=type(exc).__name__)
            compiled = None
        if compiled is not None:
            self.server.emit("reflex.compiled", {"skill": compiled["skill"]})

    def resources(self) -> dict[str, Any]:
        snapshot: dict[str, Any] = dict(resource_snapshot(self.model))
        status = self.model.status
        snapshot["standby_reason"] = (
            status.get("reason") if status.get("state") == "standby" else None
        )
        return snapshot

    def warm_model(self) -> dict[str, Any]:
        """Speculative warm-up (the companion saw the user coming): returns at once."""
        state = self.model.status.get("state")
        if not self.settings.cloud.provider and state == "standby":
            threading.Thread(target=self.lifecycle.warm, daemon=True, name="spa-warm").start()
        return {"state": state}

    # ---- the kill switch, slash commands and reflexes (ADR-0012, ADR-0061) -------------------
    def kill_switch(self) -> None:
        self.agent.stop()
        self.stop_browser_jobs()
        self.watches.pause_all()

    def _slash_undo(self) -> dict[str, Any]:
        chat_id = self.chats.active
        tasks = self.chats.undoable_tasks(chat_id, 1) if chat_id else []
        if not tasks:
            raise ValueError("Nothing in this chat can be undone.")
        result = self.task_undo.undo(tasks[0]["undo_key"], tasks[0]["chat_id"])
        return {**result, "message": _undo_message(result["undone"], result["remaining"])}

    def _slash_sleep(self) -> dict[str, Any]:
        parked = self.lifecycle.unload_if_idle("user")
        state = self.model.status.get("state")
        if parked:
            message = "The model is asleep. It wakes with your next message."
        elif state == "standby":
            message = "The model is already asleep."
        elif state == "ready" and self.settings.model.external_url:
            message = "The model runs in another program, so SPA cannot put it to sleep."
        elif state == "ready" and self.settings.idle_unload_minutes == 0:
            message = "The model is in use. Standby is set to Never, so it stays loaded."
        elif state == "ready":
            message = "The model is in use. It will sleep once it is idle."
        else:
            message = "No local model is running."
        return {"parked": parked, "state": state, "message": message}

    def _slash_watches_pause(self) -> dict[str, Any]:
        self.watches.pause_all()
        return {"halted": True, "message": "All watches are paused."}

    def _slash_watches_resume(self) -> dict[str, Any]:
        self.watches.resume_all()
        return {"halted": False, "message": "Watches are running again."}

    def fast_path(
        self, text: str, attachments: list[dict[str, Any]] | None
    ) -> dict[str, Any] | None:
        """Handle ``text`` without the model when it is one of SPA's commands or matches an
        enabled reflex; None hands it to the agent."""
        if attachments:
            return None
        try:
            slash = self.slash.run(text)
        except (ValueError, RuntimeError) as exc:
            command = " ".join(text.split()).casefold()
            return {"task_id": None, "fast_path": "slash", "command": command, "error": str(exc)}
        if slash is not None:
            return {"task_id": None, "fast_path": "slash", **slash}
        if self.agent.stopped or self.agent.busy:
            return None
        found = self.reflexes.match(text)
        if found is None:
            return None
        reflex, steps = found
        with self._reflex_lock:
            return self._run_reflex(text, reflex, steps)

    def _reflex_check(
        self, text: str, trust: dict[str, bool] | None = None
    ) -> Callable[[Tool, dict[str, Any]], Decision]:
        s = self.settings
        state = (
            trust
            if trust is not None
            else {"tainted": self.agent.tainted, "private": self.agent.private}
        )

        def check(tool: Tool, args: dict[str, Any]) -> Decision:
            return decide(
                tool,
                args,
                allowed_folders=list(s.allowed_folders),
                overrides=dict(s.risk_overrides),
                grants=Grants(always=set(s.always_allow)),
                mode=s.approval_mode,
                tainted=state["tainted"],
                private=state["private"],
                trusted_sources=frozenset(
                    m.identity() for m in s.mcp_servers if m.enabled and m.trusted_for_auto
                ),
                user_words=text,
                latest_words=text,
                tool_approvals=dict(s.tool_approvals),
                initiator="user",
            )

        return check

    def _run_reflex(
        self, text: str, reflex: dict[str, Any], steps: list[Step]
    ) -> dict[str, Any] | None:
        skill = str(reflex["skill"])
        tools = {t.name: t for t in self.tools.enabled()}
        trust = {"tainted": self.agent.tainted, "private": self.agent.private}
        check = self._reflex_check(text, trust)
        for step in steps:  # anything that would ask goes to the model, which asks properly
            tool = tools.get(step.tool)
            if tool is None or check(tool, tool.prepare(dict(step.args))).action != "allow":
                self.reflexes.fell_back(skill)
                return None
        allowed = [Path(f) for f in self.settings.allowed_folders]

        def on_step_done(tool: Tool, args: dict[str, Any]) -> None:
            reads = [Path(p) for p in tool.reads(args)]
            if tool.untrusted or any(not any(is_inside(r, f) for f in allowed) for r in reads):
                trust["tainted"] = True
            if tool.private(args) or reads:
                trust["private"] = True

        key = uuid.uuid4().hex[:12]
        task_id = f"reflex-{key}"
        self._agent_event("instruction.received", {"task_id": task_id, "text": text})
        chat_id = self.chats.active
        outcome = run_steps(
            steps,
            tools,
            check=check,
            on_change=lambda change: self.chats.record_change(key, change, chat_id),
            on_step_done=on_step_done,
        )
        self.audit.write(
            "reflex_ran", skill=skill, ok=outcome.ok, steps=len(outcome.ran), why=outcome.why
        )
        if not outcome.ok:
            self.reflexes.fell_back(skill)
            mutated = any(s.get("risk") != "read_only" for s in outcome.ran)
            if mutated:
                note = (
                    f"The {skill} reflex stopped after changing files ({outcome.why}). "
                    "Use Undo if you want to revert those changes."
                )
                self._agent_event("task.failed", {"task_id": task_id, "error": note})
                return {
                    "task_id": task_id,
                    "fast_path": "reflex",
                    "skill": skill,
                    "undo_key": key,
                    "error": note,
                }
            note = f"The {skill} reflex stopped ({outcome.why}); SPA's model takes over."
            self._agent_event("task.failed", {"task_id": task_id, "error": note})
            # The model wakes only because a check failed before any side effects ran.
            return self.agent.submit(text)
        done = f"Done with the {skill} reflex, without the model ({len(outcome.ran)} steps)."
        last = str(outcome.ran[-1]["result"]) if outcome.ran else ""
        if last:  # what the last step found or did, as the tool said it
            done = f"{done}\n\n{last}"
        self._agent_event("agent.message", {"task_id": task_id, "text": done})
        self._agent_event("task.completed", {"task_id": task_id})
        self.server.emit("reflex.ran", {"skill": skill, "task_id": task_id, "undo_key": key})
        return {"task_id": task_id, "fast_path": "reflex", "skill": skill, "undo_key": key}

    # ---- watches and the proactive inbox (ADR-0060, ADR-0061) --------------------------------
    def _find_mcp_tool(self, name: str) -> Tool | None:
        return next((t for t in self.mcp.tools if name in (t.permission_key, t.name)), None)

    def _profile_values(self) -> tuple[str, ...]:
        values = [str(v) for v in self.memory.profile().values() if v]
        return (*values, *(str(f["text"]) for f in self.memory.all()))

    def _on_routine_candidate(self, tool: str, target: str) -> None:
        """The same check done by hand three times on two days: propose a watch for it
        (quarantined: ``proposed`` until the user approves it)."""
        if self.settings.proactivity_level == "off":
            return  # with proactivity off nothing is stored (ADR-0060)
        if not self.watch_store.record_routine_use(tool, target):
            return
        if target.startswith("https://"):
            kind, where, predicate = "page", {"url": target}, {}
            name = urlsplit(target).hostname or target
        elif tool == "list_files":
            kind, where, predicate = "folder", {"path": target, "glob": "*"}, {"on": "added"}
            name = Path(target).name or target
        else:
            path = Path(target)
            kind, where = "folder", {"path": str(path.parent), "glob": path.name}
            predicate, name = {"on": "changed"}, path.name
        try:
            watch = self.watches.create(
                {"name": f"Check {name}"[:80], "kind": kind, "target": where,
                 "predicate": predicate, "level": "notice"},
                status="proposed",
            )  # fmt: skip
        except ValueError as exc:
            self.audit.write("routine_watch_refused", tool=tool, reason=str(exc)[:200])
            return
        self.audit.write("routine_watch_proposed", watch_id=watch["id"], tool=tool)
        self.server.emit("inbox.changed", {"unread_count": self.watch_store.unread_count()})

    def approve_proposal(self, params: dict[str, Any]) -> dict[str, Any]:
        """Approve a proposed watch, or raise a watch to Act after its rehearsal."""
        watch_id = params.get("watch_id")
        if not isinstance(watch_id, str) or not watch_id:
            raise ValueError("watch_id is required")
        level = params.get("level", "notice")
        watch = self.watches.get(watch_id)
        if level != "act":
            return {"approved": True, "watch": self.watches.approve_proposal(watch_id, level)}
        if watch["status"] == "proposed":
            raise ValueError("Approve the watch at Notice or Suggest first.")
        last = self.watch_store.list_inbox(watch_id=watch_id, limit=1)
        evidence = last[0].get("evidence", {}) if last else {}
        rehearsal = self.proactive.rehearse_routine(
            watch, evidence, list(self.settings.allowed_folders)
        )
        if params.get("confirm") is not True:
            return {"approved": False, "rehearsal": rehearsal}
        if not rehearsal["approvable"]:
            raise ValueError("; ".join(rehearsal["problems"]) or "The rehearsal failed.")
        if params.get("revision") != watch["revision"]:
            raise ValueError("The watch changed since the rehearsal. Rehearse it again.")
        approved = self.watches.approve_act(watch_id, watch["revision"])
        return {"approved": True, "watch": approved, "rehearsal": rehearsal}

    def egress_summary(self) -> dict[str, Any]:
        """Everything that can leave this computer, in one place (principle 1)."""
        s = self.settings
        remote = [
            {"id": m.id, "name": m.name, "host": urlsplit(m.url).hostname or ""}
            for m in s.mcp_servers
            if m.enabled and m.url and not m.command
        ]
        return {
            "cloud": {
                "on": bool(s.cloud.provider),
                "enabled": bool(s.cloud.provider),
                "provider": s.cloud.provider or None,
                "label": s.cloud.label() if s.cloud.provider else None,
            },
            "page_watches": self.watches.page_watches(),
            "remote_mcp": remote,
            "browser": {
                "on": s.browser_use,
                "enabled": s.browser_use,
                "browser": s.browser,
            },
            "updates": {"on": s.update_check, "enabled": s.update_check},
        }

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
                        self.kill_switch()
                loop.call_soon_threadsafe(stop.set)

            threading.Thread(target=control, daemon=True).start()

        port = await self.server.start(port)
        write_connection(self.folder / "connection.json", port, self.server)
        self.audit.write("core_started", port=port, version=__version__)
        print(f"spa-core {__version__} listening on 127.0.0.1:{port}", flush=True)
        self.restart_model()
        self._start_mcp()
        self._started = True
        self.lifecycle.start()
        self.watches.start()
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
            asyncio.to_thread(self.watches.stop),
            asyncio.to_thread(self.lifecycle.stop),
            asyncio.to_thread(self.learning.wait_idle, 2.0),
            asyncio.to_thread(self.model.stop),
            asyncio.to_thread(self.mcp_service.stop),
            asyncio.to_thread(self.browser.close),
        )
        await self.server.close()
        if not self.agent.busy:
            self.memory.close()
        self.watch_store.close()
        (self.folder / "connection.json").unlink(missing_ok=True)
        self.audit.write("core_stopped")


def _undo_message(undone: int, remaining: int) -> str:
    """What /undo did, in words written by code (ADR-0045)."""
    changes = "change" if undone == 1 else "changes"
    if remaining:
        left = "1 was left as it is" if remaining == 1 else f"{remaining} were left as they are"
        return f"Reversed {undone} {changes}; {left}."
    if undone:
        return f"Reversed {undone} {changes}."
    return "Nothing needed reversing."
