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
from spa_core.agent.ending import TaskEnd, closing_note, end_of
from spa_core.agent.learning import LearningCoordinator
from spa_core.agent.proactive import ProactiveRunner, routine_policy_hash, validate_routine
from spa_core.agent.recall import NAME as RECALL_TOOL
from spa_core.agent.reflex import ReflexCompiler, SlashCommands, Step, run_steps
from spa_core.agent.skills import SkillBook
from spa_core.agent.state import Action, TaskRun
from spa_core.agent.undo import TaskUndo
from spa_core.api.connection import write_connection
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import EventServer
from spa_core.config import ModelSettings, Settings, load_settings, save_settings
from spa_core.integrations.browser import installed
from spa_core.integrations.browser.pictures import browser_shows
from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.browser.veil import Veil
from spa_core.integrations.cua.constants import SERVER as CUA_SERVER
from spa_core.integrations.cua.own_browser import OwnBrowser
from spa_core.integrations.mcp import McpManager
from spa_core.integrations.win32_system import power_status
from spa_core.policy import Decision, Grants, decide, prepare_checked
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
from spa_core.services.mcp_service import end_permissions, keeps_app_secret
from spa_core.services.model_service import name_known_model
from spa_core.services.watch_service import WatchService
from spa_core.shared.paths import is_inside
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.storage.secrets import NoSecretStore, SecretStore, open_secret_store
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillStore
from spa_core.storage.watches import WatchStore, canonical_hash
from spa_core.storage.web_profile import open_web_profile
from spa_core.tools import builtin_tools
from spa_core.tools.base import Tool, ToolFailed
from spa_core.tools.builtin.browser import browser_tools_now
from spa_core.tools.builtin.browser.profile import NAME as PROFILE_TOOL
from spa_core.tools.builtin.skills import HELPERS, skill_tools, translate_tools
from spa_core.tools.registry import ToolRegistry

LOG_TIDY_SECONDS = 24 * 3600.0  # how often old log entries are dropped while SPA runs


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
        self.web_profile = open_web_profile(folder)

        self.downloads = Downloads()
        self.cloud = CloudModels(self.secrets, self.audit)
        self.model = LlamaServer(folder, lambda status: self.models.on_llama_status(status))
        # ADR-0058: the local model parks when idle; one arbiter orders who may use it.
        self.lifecycle = ModelLifecycle(
            self.model, idle_unload_minutes=self.settings.idle_unload_minutes
        )
        self.arbiter = self.lifecycle.arbiter
        self._leased = LeasedBackend(
            self._backend,
            self.arbiter,
            cancelled=lambda: self.agent.cancel_requested,
            server=self.model,
        )
        self._hold_lock = threading.Lock()
        self._task_hold: AbstractContextManager[None] | None = None
        self._started = False
        self._tidying: threading.Thread | None = None
        self.mcp = McpManager(
            lambda m, p: self.server.emit(m, p),
            self.secrets,
            on_catalog_update=lambda: self.watches.reconcile_mcp_schemas(),
        )
        self.skills = SkillStore(folder / "skills")
        self.skill_drafts = SkillDraftStore(folder / "skills")
        on = lambda: list(self.settings.enabled_skills)  # noqa: E731
        self._skill_tools = skill_tools(
            self.skills, on, lambda: self.settings.skills_trusted, self._tool_names
        )

        self.browser = BrowserSession(
            folder / "browser",
            on_user_site=self._add_user_site,
            launches=lambda: installed.launches(self.settings.browser, folder),
        )
        # One for the whole app: what the browser tools filled in, computer use hides too.
        veil = Veil(self.web_profile.get)
        self._browser_tools = browser_tools_now(
            self.browser,
            lambda: list(self.settings.user_sites),
            lambda: list(self.settings.allowed_folders),
            self.web_profile,
            veil=veil,
            on_fill=lambda entry: self.audit.write("profile_filled", **entry),
            vision=lambda: self.settings.for_agent().model.sees_images(),
            on_download=lambda entry: self.audit.write("browser_download", **entry),
            spa_browser=lambda: (
                installed.KINDS.get(self.settings.browser, installed.KINDS["edge"]).id
            ),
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
                watches=lambda: self.watches,
                watch_chat_context=lambda: (self.agent.tainted, self.agent.user_words),
            ),
            external=lambda: [
                *self.mcp.tools,
                *(self._skill_tools if on() else []),
                *(self._browser_tools() if self.settings.browser_use else []),
            ],
            settings=lambda: self.settings,
        )
        self.chat_store = ChatStore(folder / "chats.db")
        self.chats = ChatSession(
            self.chat_store,
            emit=lambda m, p: self.server.emit(m, p),
            load_history=lambda history, tainted, private, read_text: self.agent.load_history(
                history, tainted, private, read_text
            ),
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
            private=lambda: self.agent.private,
            read_text=lambda: self.agent.read_text,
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
            skill_now=self._skill_now,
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
            skills=SkillBook(self.skills, on, lambda: self.settings.skills_trusted),
            recall_search=self.chats.recall,
            record_change=self.chats.record_change,
            keep_action=self.chats.keep_action,
            on_task_starting=self._task_starting,
            on_task_finished=self._task_finished,
            effort_profile=self._effort_profile,
            step_up=self._step_up_local,
        )
        self._stepped_up = False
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
            apply_settings=self.apply_settings,
            audit=self.audit,
            emit=emit,
            closing=self._closing,
            on_start=lambda: self._start_mcp(),
            invalidate_read_grants=lambda identity: self.watches.invalidate_mcp_grants(identity),
            invalidate_read_tools=lambda keys: self.watches.invalidate_mcp_tools(keys),
            reconcile_read_grant_schemas=lambda: self.watches.reconcile_mcp_schemas(),
            access_lock=self.settings_lock,
            own_browser=OwnBrowser(
                veil, self.browser, shows=lambda: browser_shows(veil, self.browser)
            ),
        )
        self.skill_service = SkillService(
            self.skills,
            get_settings=get_settings,
            apply_settings=self.apply_settings,
            settings_lock=self.settings_lock,
            audit=self.audit,
            emit=emit,
            known_tools=self._tool_names,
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
        self._boot_id = uuid.uuid4().hex[:8]
        self._reflex_lock = threading.Lock()
        self.watch_store = WatchStore(folder / "watches.db")
        self.proactive = ProactiveRunner(
            store=self.watch_store,
            chats=self.chats,
            arbiter=self.arbiter,
            backend=lambda: self.model.backend,
            local_model_ready=self._local_model_ready,
            on_battery=lambda: power_status().on_battery,
            can_wake=lambda: self.model.status.get("reason") != "user",
            tools=lambda: [
                t for t in self.tools.enabled() if t.name not in ("propose_watch", "remove_watch")
            ],
            settings=get_settings,
            audit=self.audit,
            emit=emit,
            agent_busy=lambda: (
                self._foreground_busy() or self.watches.halted or self._closing.is_set()
            ),
            mask=lambda text: self.secrets.mask(text),
        )
        self.watches = WatchService(
            self.watch_store,
            confirm_shown=True,
            undo_available=lambda key, chat_id: (
                self.chats.claim_undo(key, chat_id) and bool(self.chats.changes(key, chat_id))
            ),
            review_origin=lambda: (
                self.chats.active or "",
                (self.agent.snapshot()["task"] or {}).get("id", ""),
            ),
            settings=get_settings,
            emit=emit,
            audit=self.audit,
            agent_busy=self._foreground_busy,
            find_tool=self._find_mcp_tool,
            mcp_tools=self._connected_mcp_watch_tools,
            mcp_operation=self.mcp.polling_operation,
            mcp_access_lock=self.settings_lock,
            mcp_reconnect=self.mcp_service.reconnect_for_poll,
            mcp_catalog_known=lambda identity: identity in self.mcp.known_catalogs,
            mcp_signed_out=lambda name: self.mcp.status.get(name, {}).get("state") == "sign_in",
            mcp_credentials=lambda server: self.mcp.credential_generation(server),
            mask=lambda text: self.secrets.mask(text),
            profile_values=self._profile_values,
            on_item=lambda watch, item: self.proactive.act(watch, item),
            on_suggest=self.proactive.suggest,
            on_analysis=self.proactive.schedule_analysis,
        )
        self.slash = SlashCommands(
            {
                "undo": self._slash_undo,
                "sleep": self._slash_sleep,
                "watches_pause": self._slash_watches_pause,
                "watches_resume": self._slash_watches_resume,
            }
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

    def apply_settings(
        self, new: Settings, *, mcp_credentials: tuple[str, dict[str, str]] | None = None
    ) -> None:
        """Save the user's new settings and restart what they affect."""
        with self.settings_lock:
            old = self.settings
            name_known_model(new)
            previous = {server.id: server for server in old.mcp_servers}
            changed: set[str] = set()
            for server in new.mcp_servers:
                before = previous.get(server.id)
                if before and before.identity() != server.identity():
                    server.trusted_for_auto = False
                    changed.add(before.identity())
            # What was allowed for a server as it was does not return if it is changed back.
            end_permissions(new, changed)
            connected_id = None
            if mcp_credentials is not None:
                connected_id, credentials = mcp_credentials
                after = next((s for s in new.mcp_servers if s.id == connected_id), None)
                self.secrets.commit_mcp(
                    connected_id,
                    credentials,
                    reconnect=connected_id in previous,
                    save_settings=lambda: save_settings(new),
                    keep_app_secret=keeps_app_secret(previous.get(connected_id), after),
                )
            else:
                save_settings(new)
            self.settings = new
            self.settings_revision = uuid.uuid4().hex
            self.audit.write("settings_changed", by="user", approval_mode=new.approval_mode)
            if old.log_days != new.log_days:
                self.audit.prune(new.log_days)
            self.models.switch_model(old, new)
            self.mcp_service.reconcile_secrets_on_settings_change(
                old, new, connected_id=connected_id
            )
            if (
                connected_id
                or new.mcp_servers != old.mcp_servers
                or new.computer_use != old.computer_use
            ):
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
        if self.settings.proactivity_level != "off" and event.get("task_id"):
            task_events = {
                "task.waiting": ("task_waiting", "A task is waiting for you"),
                "approval.requested": ("task_waiting", "A task is waiting for approval"),
                "task.failed": ("task_failed", "A task failed"),
                "task.cancelled": ("task_stopped", "A task stopped early"),
            }
            notice = task_events.get(method)
            if method == "agent.thinking" and event.get("step") == "last":
                notice = ("task_stopped", "A task stopped early")
            elif method == "task.completed" and event.get("outcome") == "unsure":
                notice = ("task_unsure", "SPA is unsure a task succeeded")
            elif method == "task.completed" and event.get("outcome") == "asked":
                notice = ("task_waiting", "SPA asked you a question")
            if notice is not None:
                kind, title = notice
                key = (
                    event["event_id"]
                    if kind == "task_waiting"
                    else f"{self._boot_id}:{event['task_id']}"
                )
                try:
                    self.watches.post_spa_event(
                        kind, str(key), title, "See the task's chat for details."
                    )
                except ValueError:
                    self.audit.write("spa_watch_event_refused", event_kind=kind)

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

    def mcp_catalog(self) -> dict[str, Any]:
        return self.mcp_service.catalog()

    def mcp_registry_search(self, query: str) -> dict[str, Any]:
        return self.mcp_service.registry_search(query)

    def mcp_open_link(self, url: str) -> dict[str, Any]:
        return self.mcp_service.open_link(url)

    def mcp_connect(self, params: dict[str, Any]) -> dict[str, Any]:
        return self.mcp_service.connect(params)

    def mcp_cancel_connect(
        self,
        *,
        connect_id: str | None = None,
        url: str | None = None,
        server_id: str | None = None,
    ) -> dict[str, Any]:
        return self.mcp_service.cancel_connect(connect_id=connect_id, url=url, server_id=server_id)

    def mcp_disconnect(self, server_id: str) -> dict[str, Any]:
        return self.mcp_service.disconnect(server_id)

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

    def skill_trust(self, name: str, digest: str, on: bool) -> dict[str, Any]:
        return self.skill_service.trust(name, digest, on)

    def _skill_now(self, name: str) -> tuple[str, frozenset[str] | None] | None:
        """A skill's files as they are and the tools its list leaves, for its reflex."""
        skill = self.skills.get(name)
        if skill is None:
            return None
        if not skill.allowed_tools:
            return skill.digest, None
        allowed, _ = translate_tools(skill.allowed_tools, self._tool_names())
        return skill.digest, frozenset(allowed) | HELPERS

    def _tool_names(self) -> set[str]:
        """Every tool SPA has, also the ones turned off: what a skill's list is checked
        against."""
        every = (*self.tools.all(), *self._browser_tools(), *self._skill_tools)
        # The profile tool is offered only while details are saved, but SPA always has it.
        return {t.name for t in every} | {RECALL_TOOL, PROFILE_TOOL}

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

    def learning_skill_history(self, name: str | None = None) -> dict[str, Any]:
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
        data = effort_of(self.settings.model.alias or "")
        if not data.get("step_up"):
            data["step_up"] = self.models.available_step_up()
        return EffortProfile.from_data(data)

    def _step_up_local(self, target_alias: str) -> Any | None:
        """Local-only Rung 2 model step-up (ADR-0056, ADR-0072)."""
        if self.settings.cloud.provider:
            return None
        upgraded = self.models.step_up_local(target_alias, cancelled=self.agent._cancel.is_set)
        if upgraded is None:
            return None
        self._stepped_up = True
        return self._leased

    def _task_starting(self) -> None:
        self._start_dead_model()
        self.learning.preempt()
        self.reflexes.task_starting()
        with self._hold_lock:
            if self._task_hold is None:
                hold = self.arbiter.hold()
                hold.__enter__()
                self._task_hold = hold

    def _start_dead_model(self) -> None:
        """SPA's model program may have died while no task ran, as after a graphics driver reset:
        start it again for this task, which then waits for it as for a parked one (ADR-0075)."""
        if self.settings.cloud.provider or self.model.status.get("state") != "error":
            return
        if self.model.restart_if_dead(self.model.generation):
            self.audit.write("repair", repair="model_restart")

    def _task_finished(self, run: TaskRun) -> None:
        with self._hold_lock:
            hold, self._task_hold = self._task_hold, None
        if hold is not None:
            hold.__exit__(None, None, None)
        if self._stepped_up:
            self._stepped_up = False
            self.models.restore_configured_local()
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

    def _foreground_busy(self) -> bool:
        return self.agent.busy or self._reflex_lock.locked()

    def fast_path(
        self, text: str, attachments: list[dict[str, Any]] | None
    ) -> dict[str, Any] | None:
        """Handle ``text`` without the model when it is one of SPA's commands or matches an
        enabled reflex; None hands the original message and attachments to the agent."""
        if attachments:
            # Fixed steps only see the typed command. The agent owns attachment handling,
            # including the ephemeral selection and Summon initiator (ADR-0059).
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
        state = trust if trust is not None else self._chat_marks()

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
                read_text=state["read_text"],
                trusted_sources=frozenset(
                    m.identity() for m in s.mcp_servers if m.enabled and m.trusted_for_auto
                ),
                user_words=text,
                latest_words=text,
                tool_approvals=dict(s.tool_approvals),
                initiator="user",
            )

        return check

    def _chat_marks(self) -> dict[str, bool]:
        """What the policy needs to know about the chat a reflex runs in (ADR-0057)."""
        agent = self.agent
        return {"tainted": agent.tainted, "private": agent.private, "read_text": agent.read_text}

    def _run_reflex(
        self, text: str, reflex: dict[str, Any], steps: list[Step]
    ) -> dict[str, Any] | None:
        skill = str(reflex["skill"])
        tools = {t.name: t for t in self.tools.enabled()}
        trust = self._chat_marks()
        check = self._reflex_check(text, trust)

        def would_run(step: Step) -> bool:
            tool = tools.get(step.tool)
            if tool is None:
                return False
            try:
                args = prepare_checked(tool, dict(step.args))
            except (ToolFailed, OSError, ValueError):
                return False  # the model meets the refusal or the error and can say so
            return check(tool, args).action == "allow"

        if not all(map(would_run, steps)):  # what would ask goes to the model, which asks
            self.reflexes.fell_back(skill)
            return None
        allowed = [Path(f) for f in self.settings.allowed_folders]

        def on_step_done(tool: Tool, args: dict[str, Any]) -> None:
            reads = [Path(p) for p in tool.reads(args)]
            if tool.untrusted or any(not any(is_inside(r, f) for f in allowed) for r in reads):
                trust["tainted"] = True
            if tool.private(args) or reads:
                trust["private"] = True
            if tool.reads_text:
                trust["read_text"] = True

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
            prepare_step=prepare_checked,
        )
        self.audit.write(
            "reflex_ran", skill=skill, ok=outcome.ok, steps=len(outcome.ran), why=outcome.why
        )
        if outcome.sign_in is not None:
            # The model would meet the same refusal, so the task ends here. It says nothing
            # about the reflex.
            ended = end_of(outcome.sign_in)
            done = [
                Action("", s["tool"], state="ok") for s in outcome.ran if s["risk"] != "read_only"
            ]
            note = closing_note(ended, done, text)
            self._agent_event("agent.message", {"task_id": task_id, "text": note})
            self._agent_event(
                "task.failed", {"task_id": task_id, "error": ended.why, "end": ended.to_event()}
            )
            return {
                "task_id": task_id,
                "fast_path": "reflex",
                "skill": skill,
                "undo_key": key,
                "error": ended.why,
            }
        if not outcome.ok:
            self.reflexes.fell_back(skill)
            ended = TaskEnd("error", f"The {skill} reflex stopped.")
            mutated = any(s.get("risk") != "read_only" for s in outcome.ran)
            if mutated:
                note = (
                    f"The {skill} reflex stopped after changing files ({outcome.why}). "
                    "Use Undo if you want to revert those changes."
                )
                self._agent_event(
                    "task.failed", {"task_id": task_id, "error": note, "end": ended.to_event()}
                )
                return {
                    "task_id": task_id,
                    "fast_path": "reflex",
                    "skill": skill,
                    "undo_key": key,
                    "error": note,
                }
            note = f"The {skill} reflex stopped ({outcome.why}); SPA's model takes over."
            self._agent_event(
                "task.failed", {"task_id": task_id, "error": note, "end": ended.to_event()}
            )
            # The model wakes only because a check failed before any side effects ran.
            return self.agent.submit(text)
        done = f"Done with the {skill} reflex, without the model ({len(outcome.ran)} steps)."
        last = str(outcome.ran[-1]["result"]) if outcome.ran else ""
        if last:  # what the last step found or did, as the tool said it
            done = f"{done}\n\n{last}"
        self._agent_event("agent.message", {"task_id": task_id, "text": done})
        self._agent_event("task.completed", {"task_id": task_id, "end": TaskEnd("done").to_event()})
        self.server.emit("reflex.ran", {"skill": skill, "task_id": task_id, "undo_key": key})
        return {"task_id": task_id, "fast_path": "reflex", "skill": skill, "undo_key": key}

    # ---- watches and the proactive inbox (ADR-0060, ADR-0061) --------------------------------
    def _connected_mcp_watch_tools(self) -> list[Tool]:
        enabled = {server.identity() for server in self.settings.mcp_servers if server.enabled}
        return [
            t for t in self.tools.enabled()
            if t.source not in ("builtin", CUA_SERVER, "computer") and t.server_identity in enabled
        ]  # fmt: skip

    def _find_mcp_tool(self, name: str) -> Tool | None:
        return next(
            (t for t in self._connected_mcp_watch_tools() if name in (t.permission_key, t.name)),
            None,
        )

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
        if params.get("level") != "act":
            with self.settings_lock:
                watch = self.watches.get(watch_id)
                if watch["status"] != "proposed":
                    raise ValueError("That automation is no longer waiting for approval.")
                version = params.get("expected_version")
                if version is not None and (
                    type(version) is not int or version != watch["version"]
                ):
                    raise ValueError("This proposal changed. Review it again.")
                level = params.get("level", watch["level"])
                review = self.watch_store.review(watch_id)
                token = params.get("review_token", "")
                if (review or token) and token != canonical_hash(watch):
                    raise ValueError("This proposal changed. Review it again.")
                analysis = self.watch_store.analysis(watch_id)
                if analysis:
                    if params.get("allow_local_task") is not True or level != "notice":
                        raise ValueError("Review the local task and its wake permission.")
                    approved = self.watches.approve_analysis(
                        watch,
                        token,
                        lambda resolved: self.proactive.analysis_scope(resolved, analysis["spec"]),
                    )
                elif review and review["replaces"] and watch["kind"] != "mcp":
                    approved = self.watches.accept_edit(watch, level, token)
                elif watch["kind"] == "mcp":
                    approved = self.watches.approve_mcp_proposal(
                        watch, level, token, params.get("mcp_binding")
                    )
                else:
                    approved = self.watches.approve_proposal(
                        watch_id, level, expected_version=watch["version"]
                    )
                return {"approved": True, "watch": approved}
        with self.settings_lock:
            watch = self.watches.get(watch_id)
            if watch["status"] == "proposed":
                raise ValueError("Approve the watch at Notice or Suggest first.")
            confirm = params.get("confirm") is True
            rehearsal = self._routine_rehearsal(watch, stage=not confirm)
            if not confirm:
                return {"approved": False, "rehearsal": rehearsal}
            revision = params.get("revision")
            if type(revision) is not int or revision != watch["revision"]:
                raise ValueError("The watch changed since the rehearsal. Rehearse it again.")
            dry_run_hash = params.get("dry_run_hash")
            if dry_run_hash != rehearsal["dry_run_hash"]:
                raise ValueError("The dry run changed. Review the rehearsal again.")
            if not rehearsal["approvable"]:
                raise ValueError(". ".join(rehearsal["problems"]) or "The rehearsal failed.")
            approved = self.watches.approve_act(
                watch_id, revision=revision, dry_run_hash=dry_run_hash
            )
            return {"approved": True, "watch": approved, "rehearsal": rehearsal}

    def _routine_rehearsal(self, watch: dict[str, Any], *, stage: bool) -> dict[str, Any]:
        evidence, sample = self.watches.rehearsal_evidence(watch)
        rehearsal = self.proactive.rehearse_routine(
            watch,
            evidence,
            list(self.settings.allowed_folders),
            sample_source=sample,
        )
        if (
            stage
            and rehearsal["approvable"]
            and not self.watch_store.save_rehearsal(
                watch["id"],
                watch["revision"],
                rehearsal["dry_run_hash"],
                routine_policy_hash(self.settings),
            )
        ):
            raise ValueError("The watch changed during its rehearsal. Rehearse it again.")
        return rehearsal

    def save_routine(
        self, watch_id: str, steps: Any, *, expected_version: int | None = None
    ) -> dict[str, Any]:
        with self.settings_lock:
            watch = self.watches.save_routine(watch_id, steps, expected_version=expected_version)
            return {"watch": watch, "rehearsal": self._routine_rehearsal(watch, stage=True)}

    def save_skill_as_routine(self, params: dict[str, Any]) -> dict[str, Any]:
        with self.settings_lock:
            skill_name = params.get("skill")
            if (
                not isinstance(skill_name, str)
                or skill_name not in self.settings.enabled_skills
                or self.skills.get(skill_name) is None
            ):
                raise ValueError("Choose an existing enabled skill.")
            target = params.get("target")
            if not isinstance(target, dict):
                raise ValueError("A routine needs a target object.")
            kind = params.get("kind", "folder" if "path" in target else "time")
            if kind not in ("folder", "time"):
                raise ValueError("A skill routine needs a folder or time trigger.")
            steps = validate_routine(params.get("steps"))
            watch = self.watches.create(
                {"name": params.get("name") or skill_name, "kind": kind, "target": target,
                 "level": "suggest", "predicate": {"routine": steps}}, status="proposed",
            )  # fmt: skip
            rehearsal = self._routine_rehearsal(watch, stage=True)
            self.audit.write("skill_saved_as_routine", skill=skill_name, watch_id=watch["id"])
            return {"watch": watch, "rehearsal": rehearsal}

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
        self._tidying = threading.Thread(target=self._tidy_log, daemon=True, name="spa-log")
        self._tidying.start()
        print(f"spa-core {__version__} listening on 127.0.0.1:{port}", flush=True)
        self.restart_model()
        enabled_mcp = {server.identity() for server in self.settings.mcp_servers if server.enabled}
        granted_mcp = {grant["server_identity"] for grant in self.watch_store.list_read_grants()}
        for identity in granted_mcp - enabled_mcp:
            self.watches.invalidate_mcp_grants(identity)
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

    def _tidy_log(self) -> None:
        """What SPA keeps, looked after in the background, at start and once a day: old data is
        cleaned after an upgrade and log entries past the chosen age go (ADR-0073)."""
        while True:
            self._clean_old_data()
            self.audit.prune(self.settings.log_days)
            if self._closing.wait(LOG_TIDY_SECONDS):
                return

    def _clean_old_data(self) -> None:
        """Clean what an earlier version saved. The log and the chats are done apart, so one
        that can't be done yet never holds back the other; what failed is tried again."""
        parts = (
            ("log", self._clean_old_log),
            ("chats", lambda: self.chat_store.clean(self._closing)),
        )
        for part, clean in parts:
            try:
                if not clean() and not self._closing.is_set():
                    self.audit.write("cleanup_failed", part=part)
            except Exception as exc:  # SPA works meanwhile
                self.audit.write("cleanup_failed", part=part, error=type(exc).__name__)

    def _clean_old_log(self) -> bool:
        if self.chat_store.log_cleaned():
            return True
        if not self.audit.upgrade(self._closing):
            return False
        self.chat_store.set_log_cleaned()
        return True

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
        await asyncio.to_thread(self.proactive.wait_analysis)
        if self._tidying:
            await asyncio.to_thread(self._tidying.join, 10.0)
        if not self.agent.busy:
            self.memory.close()
            self.chats.close()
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
