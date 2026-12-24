"""Proactive watches (ADR-0060): a scheduler polls while its delivery worker handles results.

- With ``proactivity_level == "off"`` (the default) the thread does not start.
- A check that finds nothing writes its progress and emits **no** event, so the companion's and
  the model's idle timers are never reset by a background poll.
- Only a real change can make an inbox item; ``NoticeGate`` decides whether it may interrupt.
  ``notice.created``, ``inbox.changed`` and ``watch.status`` are emitted only on real changes.
- On battery every source's interval is stretched 4x, page watches wait, and no digest is
  written. Reminders are never stretched: each keeps the exact instant it is due (ADR-0065).
- The scheduler checks and shows reminders itself. Folders, pages and connected apps are read by a
  few source workers, so a blocked one delays only itself.
- Stop, Off, a pause, an edit or a removal throws away what an unfinished check would report.
- Targets are checked against secrets, SPA's own data and protected folders when a watch is made
  and again before every check.
- The kill switch (``pause_all``) stops every check until the user resumes watches.

Only the user creates, changes or deletes a watch: the service never rewrites a definition on
its own. A noisy or failing watch is held through ``watch_state.paused_reason`` instead.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Queue
from typing import Any, cast
from urllib.parse import urlsplit

from spa_core.agent.proactive import first_file_evidence, validate_routine
from spa_core.config import McpServerSettings, Settings
from spa_core.integrations.mcp import McpPollingOperation, display_tool_name
from spa_core.integrations.win32_system import (
    FocusState,
    PowerStatus,
    power_status,
    user_focus_busy,
)
from spa_core.policy.private_text import mentions
from spa_core.services.sensors import (
    FolderSensor,
    McpSensor,
    NoticeGate,
    PageSensor,
    Reading,
    ScheduleSensor,
    Sensor,
    SensorError,
    SpaEvents,
    SpaSensor,
    TargetRefused,
)
from spa_core.services.sensors.gate import Verdict, in_quiet_hours
from spa_core.services.sensors.mcp_sensor import (
    HUD_FIELDS,
    McpUnavailable,
    operation_scope,
    read_grant,
    watch_scope,
)
from spa_core.services.sensors.schedule_sensor import describe_schedule, schedule_of
from spa_core.services.sensors.spa_sensor import cursor_key
from spa_core.shared.text import clip_strings
from spa_core.storage.audit import AuditLog
from spa_core.storage.watches import (
    NewItem,
    WatchConflict,
    WatchKind,
    WatchLevel,
    WatchPatch,
    WatchStatePatch,
    WatchStore,
    canonical_hash,
)
from spa_core.tools.base import SignInEnded, Tool, ToolFailed

LEVELS = ("off", "notice", "suggest", "act")
KINDS = ("time", "folder", "page", "mcp", "spa")
# The shortest interval per kind, in seconds; page watches respect site terms and rate limits.
FLOORS = {"time": 30, "folder": 60, "page": 900, "mcp": 300, "spa": 30}
DEFAULT_INTERVALS = {"time": 60, "folder": 300, "page": 3600, "mcp": 900, "spa": 60}
MAX_INTERVAL_S = 7 * 24 * 3600
BATTERY_STRETCH = 4
# How much of a watch's id the chat tools show: short enough for a small model to copy.
SHORT_ID = 8
MAX_ERRORS = 5
MAX_WATCHES = 50
TICK_S = 15.0
# Finished one-time reminders are history: they do not use up the watches a person can have.
MAX_FINISHED = 200
KILL_SWITCH = "kill_switch"
MAX_SOURCE_WORKERS = 4
# A source that answers later than this is treated as failed, and its late answer is ignored.
SOURCE_TIMEOUT_S = 120.0
# A notice the companion did not confirm is handed over again after this long.
OFFER_AGAIN = timedelta(seconds=60)
KEEP_ITEMS = timedelta(days=90)
MAX_FILES_PER_ACT_BATCH = 20

# What each kind's target and predicate may hold. Anything else is refused when a watch is made or
# changed, so nothing a person was not shown can ride along in a definition (ADR-0065).
TARGET_FIELDS: dict[str, set[str]] = {
    "time": {"at", "once_at", "every_s", "in_minutes", "days", "label"},
    "folder": {"path", "glob", "recursive"},
    "page": {"url"},
    "mcp": {"tool", "arguments", "args"},
    "spa": {"event"},
}
PREDICATE_FIELDS: dict[str, set[str]] = {
    "time": {"urgent"},
    "folder": {"on", "glob"},
    "page": {"contains", "anchor", "anchor_end", "ignore_noise"},
    "mcp": {"contains", "field", "match_any", "importance"},
    "spa": set(),
}
PROPOSAL_FIELDS = {
    "name", "kind", "target", "predicate", "condition", "instruction", "interval_s", "level",
    "status", "enabled", "analysis", "replaces", "original",
}  # fmt: skip

Emit = Callable[[str, dict[str, Any]], None]
Delivery = tuple[dict[str, Any], bool]
DeliveryQueue = Queue[list[Delivery] | None]


def effective_level(watch_level: str, global_level: str) -> str:
    """A watch's level, never above the global one."""
    a = LEVELS.index(watch_level) if watch_level in LEVELS else 0
    b = LEVELS.index(global_level) if global_level in LEVELS else 0
    return LEVELS[min(a, b)]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _number(value: Any, name: str) -> int | None:
    """An optional version the caller saw. A wrong type is refused, never treated as absent."""
    if value is not None and type(value) is not int:
        raise ValueError(f"{name} must be a whole number")
    return value


def lifecycle(watch: dict[str, Any], paused_reason: Any) -> str:
    """What a watch is really doing: a finished or held one is still ``active`` in the store."""
    if watch["status"] == "proposed":
        return "proposed"
    if paused_reason == "completed":
        return "completed"
    if watch["status"] == "paused" or paused_reason == KILL_SWITCH:
        return "paused"
    return "held" if paused_reason else "active"


@dataclass
class SourceRun:
    """One worker reading one source. It may publish only while its scheduler still runs."""

    stop: threading.Event
    started: float = field(default_factory=time.monotonic)
    watch: dict[str, Any] = field(default_factory=dict)
    expired: bool = False
    thread: threading.Thread | None = None

    def live(self) -> bool:
        return not self.expired and not self.stop.is_set()


def _focus_reason(focus: FocusState) -> str:
    return (focus.reason or "busy") if focus.busy else ""


def _due(next_check_at: Any, now: datetime) -> bool:
    if not isinstance(next_check_at, str) or not next_check_at:
        return True
    try:
        return datetime.fromisoformat(next_check_at) <= now
    except ValueError:
        return True


class WatchService:
    def __init__(
        self,
        store: WatchStore,
        *,
        settings: Callable[[], Settings],
        review_origin: Callable[[], tuple[str, str]] = lambda: ("", ""),
        undo_available: Callable[[str, str], bool] = lambda key, chat_id: True,
        emit: Emit,
        audit: AuditLog,
        agent_busy: Callable[[], bool] = lambda: False,
        find_tool: Callable[[str], Tool | None] = lambda name: None,
        mcp_tools: Callable[[], list[Tool]] = list,
        mcp_operation: Callable[[Tool], McpPollingOperation | None] = lambda tool: None,
        mcp_access_lock: Any = None,
        mcp_reconnect: Callable[[], None] = lambda: None,
        mcp_catalog_known: Callable[[str], bool] = lambda identity: False,
        mcp_signed_out: Callable[[str], bool] = lambda name: False,
        mcp_credentials: Callable[[McpServerSettings], str] = lambda server: "",
        mask: Callable[[str], str] = lambda text: text,
        profile_values: Callable[[], tuple[str, ...]] = tuple,
        power: Callable[[], PowerStatus] = power_status,
        focus: Callable[[], FocusState] = user_focus_busy,
        on_item: Callable[[dict[str, Any], dict[str, Any]], object] | None = None,
        on_suggest: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        on_analysis: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        sensors: dict[str, Sensor] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        tick_s: float = TICK_S,
        source_timeout_s: float = SOURCE_TIMEOUT_S,
        confirm_shown: bool = False,
    ) -> None:
        """``on_item`` runs an Act-level watch's approved routine. With ``confirm_shown`` a notice
        counts as shown, and against the day's budget, only once the companion calls
        ``presented``; until then it is handed over again."""
        self._store = store
        self._review_origin = review_origin
        self._undo_available = undo_available
        self._settings = settings
        self._emit = emit
        self._audit = audit
        self._agent_busy = agent_busy
        self._mask = mask
        self._profile_values = profile_values
        self._power = power
        self._on_item = on_item
        self._on_suggest = on_suggest
        self._on_analysis = on_analysis
        self._mcp_tools = mcp_tools
        self._mcp_reconnect = mcp_reconnect
        self._mcp_catalog_known = mcp_catalog_known
        self._mcp_signed_out = mcp_signed_out
        self._mcp_credentials = mcp_credentials
        self._mcp_access_lock = mcp_access_lock or threading.RLock()
        self._clock = clock
        self._tick_s = max(0.05, tick_s)
        self._focus_busy = lambda: _focus_reason(focus())
        self.spa_events = SpaEvents()
        self._seed_spa_events()
        self._mcp_sensor = McpSensor(
            find_tool, operation=mcp_operation, find_read_grant=self._store.find_read_grant,
            watch_live=self._mcp_live, invalidate=self._invalidate_mcp_grant,
            access_lock=self._mcp_access_lock, audit=self._audit.write, mask=self._mask,
        )  # fmt: skip
        self._sensors: dict[str, Sensor] = {
            "folder": FolderSensor(lambda: list(self._settings().allowed_folders)),
            "page": PageSensor(),
            "time": ScheduleSensor(),
            "mcp": self._mcp_sensor,
            "spa": SpaSensor(self.spa_events),
            **(sensors or {}),
        }
        self.gate = NoticeGate(
            focus_busy=lambda: self._focus_busy(),  # one answer for the gate and the release
            agent_busy=agent_busy,
            ledger=self._store,
        )
        self._confirm_shown = confirm_shown
        self._source_timeout_s = source_timeout_s
        self._sources: dict[str, SourceRun] = {}
        self._publish = threading.RLock()  # held while a check's result is written
        self._release_lock = threading.Lock()
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()  # one check at a time: the thread or a test
        self._act_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._delivery_thread: threading.Thread | None = None
        self._deliveries: DeliveryQueue = Queue()
        self._halted = False  # the kill switch

    # ---- the scheduler -----------------------------------------------------------------------
    @property
    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def halted(self) -> bool:
        return self._halted

    def start(self) -> bool:
        """Start the scheduler thread, unless proactivity is off. Returns whether it runs."""
        if self._settings().proactivity_level == "off":
            return False
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._store.prune_items(_iso(self._clock() - KEEP_ITEMS))
                self._stop = threading.Event()
                self._deliveries = Queue()
                args = (self._stop, self._deliveries)
                self._thread = threading.Thread(
                    target=self._loop, args=args, daemon=True, name="spa-watches"
                )
                self._delivery_thread = threading.Thread(
                    target=self._delivery_loop, args=args, daemon=True, name="spa-watch-delivery"
                )
                self._delivery_thread.start()
                self._thread.start()
        return True

    def stop(self, timeout_s: float = 5.0) -> None:
        deadline = time.monotonic() + timeout_s
        with self._publish:  # nothing is published under the old scheduler after this
            self._stop.set()
        with self._lock:
            worker, self._thread = self._thread, None
            delivery, self._delivery_thread = self._delivery_thread, None
            self._deliveries.put(None)
            sources = [run.thread for run in self._sources.values()]
        for thread in (worker, delivery, *sources):
            if thread is not None and thread is not threading.current_thread():
                thread.join(max(0.0, deadline - time.monotonic()))

    def reconcile(self) -> None:
        """Follow the global level after a settings change: off stops the thread. Turning it on
        again does not replay what was missed or held back meanwhile (ADR-0065)."""
        if self._settings().proactivity_level == "off":
            self.stop()
            self._store.drop_pending()
        else:
            if not self.running:
                self._skip_missed()
            self.start()

    def _loop(self, stop: threading.Event, work: DeliveryQueue) -> None:
        while not stop.wait(self._tick_s):
            try:
                self._run_lanes(stop, work)
            except Exception as exc:  # a bad watch must not end the scheduler
                self._audit.write("watch_tick_failed", error=type(exc).__name__)

    def _run_lanes(self, stop: threading.Event, work: DeliveryQueue) -> None:
        """One scheduler tick: ring what is due here, and hand every source to a worker."""
        now, s, power = self._clock(), self._settings(), self._power()
        if self._halted or s.proactivity_level == "off":
            return
        due = self._due_watches(now, power, s)
        later: list[Delivery] = []
        for watch, state in due:
            if watch["kind"] != "time":
                continue
            try:
                delivery = self._check(watch, state, now, power, s, lambda: not stop.is_set())
            except Exception as exc:  # one bad reminder must not silence the others
                self._audit.write(
                    "watch_tick_failed", watch_id=watch["id"], error=type(exc).__name__
                )
                continue
            if delivery is None:
                continue
            row, interrupt = delivery
            if watch["predicate"].get("routine") or row["evidence"].get("scheduled_analysis"):
                later.append(delivery)  # files and the model may be slow: the delivery worker's
            else:
                self._present(watch, row, interrupt, now)
        self._start_sources([pair for pair in due if pair[0]["kind"] != "time"], stop, work)
        self._release(now)
        if later or work.empty():
            work.put(later)

    def _start_sources(
        self,
        due: list[tuple[dict[str, Any], dict[str, Any]]],
        stop: threading.Event,
        work: DeliveryQueue,
    ) -> None:
        """Give each source its own worker: at most one per source, and a few in all."""
        self._expire_sources()
        if not due:
            return
        servers = {g["watch_id"]: g["server_identity"] for g in self._store.list_read_grants()}
        batches: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
        for watch, state in due:
            where = watch["kind"]
            if where == "mcp":
                where = f"mcp:{servers.get(watch['id'], watch['target'].get('tool'))}"
            elif where == "page":
                where = f"page:{urlsplit(str(watch['target'].get('url'))).hostname}"
            batches.setdefault(where, []).append((watch, state))
        with self._lock:
            for where, batch in batches.items():
                if sum(not run.expired for run in self._sources.values()) >= MAX_SOURCE_WORKERS:
                    break
                if where in self._sources or stop.is_set():
                    continue
                run = SourceRun(stop, watch=batch[0][0])
                run.thread = threading.Thread(
                    target=self._read_source, args=(where, run, batch, work), daemon=True,
                    name="spa-watch-source",
                )  # fmt: skip
                self._sources[where] = run
                run.thread.start()

    def _read_source(
        self,
        where: str,
        run: SourceRun,
        batch: list[tuple[dict[str, Any], dict[str, Any]]],
        work: DeliveryQueue,
    ) -> None:
        try:
            for watch, state in batch:
                if not run.live() or self._halted or self._settings().proactivity_level == "off":
                    return
                run.watch, run.started = watch, time.monotonic()
                try:
                    delivery = self._check(
                        watch, state, self._clock(), self._power(), self._settings(), run.live
                    )
                except Exception as exc:
                    self._audit.write(
                        "watch_tick_failed", watch_id=watch["id"], error=type(exc).__name__
                    )
                    continue
                if delivery is not None:
                    work.put([delivery])
        finally:
            with self._lock:
                if self._sources.get(where) is run:
                    del self._sources[where]

    def _expire_sources(self) -> None:
        """Count a source that does not answer as failed. Its worker cannot be stopped, so the
        source stays taken until it ends, and what it finally returns is ignored."""
        late = []
        with self._publish, self._lock:
            for run in self._sources.values():
                if not run.expired and time.monotonic() - run.started > self._source_timeout_s:
                    run.expired = True
                    late.append(run.watch)
        for watch in late:
            self._audit.write("watch_source_timeout", watch_id=watch["id"])
            errors = int((self._store.get_state(watch["id"]) or {}).get("error_count") or 0) + 1
            wait = timedelta(seconds=self._interval(watch, self._power()))
            updated = self._store.update_state(
                watch["id"], expected_revision=watch["revision"], require_active=True,
                error_count=errors, next_check_at=_iso(self._clock() + wait),
            )  # fmt: skip
            if updated and errors >= MAX_ERRORS:
                self._hold(watch, "errors", "The source did not answer in time.")

    def _delivery_loop(self, stop: threading.Event, work: DeliveryQueue) -> None:
        while not stop.is_set():
            job = work.get()
            if job is None or stop.is_set():
                return
            try:
                self._deliver(job, stop=stop)
            except Exception as exc:
                self._audit.write("watch_delivery_failed", error=type(exc).__name__)

    def _seed_spa_events(self) -> None:
        """Advance SPA's event counter past any persisted SPA-watch cursor on startup."""
        for watch in self._store.list_watches():
            if watch.get("kind") != "spa":
                continue
            state = self._store.get_state(watch["id"]) or {}
            key = cursor_key(state.get("cursor"))
            if key:
                self.spa_events.advance_past(key)

    def tick(self, now: datetime | None = None) -> int:
        """Check every due watch once and deliver its notices synchronously."""
        checked, deliveries = self._poll(now or self._clock())
        if deliveries is not None:
            self._deliver(deliveries, now=now)
        return checked

    def _poll(self, now: datetime) -> tuple[int, list[Delivery] | None]:
        s = self._settings()
        if self._halted or s.proactivity_level == "off":
            return 0, None
        power = self._power()
        checked = 0
        deliveries: list[Delivery] = []
        with self._poll_lock:
            for watch, state in self._due_watches(now, power, s):
                if self._halted or self._settings().proactivity_level == "off":
                    break
                delivery = self._check(watch, state, now, power, s)
                if delivery is not None:
                    deliveries.append(delivery)
                checked += 1
        return checked, deliveries

    def _due_watches(
        self, now: datetime, power: PowerStatus, s: Settings
    ) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """The watches to check now with their progress: reminders first, then the longest wait."""
        due = []
        for watch in self._store.list_watches("active"):
            if effective_level(watch["level"], s.proactivity_level) == "off":
                continue
            state = self._store.get_state(watch["id"]) or {}
            if state.get("paused_reason"):
                continue
            if watch["kind"] == "page" and power.on_battery:
                continue  # page watches wait for the charger (ADR-0058)
            if self._is_due(watch, state, now):
                due.append((watch, state))
        return sorted(
            due, key=lambda pair: (pair[0]["kind"] != "time", pair[1].get("next_check_at") or "")
        )

    def _is_due(self, watch: dict[str, Any], state: dict[str, Any], now: datetime) -> bool:
        sensor = self._sensors[watch["kind"]]
        if not isinstance(sensor, ScheduleSensor):
            return _due(state.get("next_check_at"), now)
        # Asking the clock costs nothing, so a reminder follows a changed time zone or clock, and
        # its progress is written only when it changes.
        try:
            reading = sensor.check(watch["target"], watch["predicate"], state.get("cursor"), now)
        except (TargetRefused, ValueError, KeyError, TypeError):
            return True  # the check itself records what is wrong
        return reading.changed or reading.cursor != state.get("cursor")

    def _deliver(
        self,
        deliveries: list[Delivery],
        *,
        stop: threading.Event | None = None,
        now: datetime | None = None,
    ) -> None:
        when = now or self._clock()
        for row, interrupt in deliveries:
            if stop is not None and stop.is_set():
                return
            current = self._store.get_item(row["id"])
            if current is None:
                continue
            row = current
            watch = self._store.get_watch(row["watch_id"])
            if watch is None:
                continue
            live_settings = self._settings()
            live_level = effective_level(watch["level"], live_settings.proactivity_level)
            if row["evidence"].get("scheduled_analysis") and self._on_analysis:
                self._on_analysis(watch, row)
                continue
            if (
                self._on_suggest is not None
                and live_level == "suggest"
                and not self._halted
                and watch["status"] == "active"
                and watch["revision"] == row["watch_revision"]
            ):
                self._on_suggest(watch, row)
            self._present(watch, row, interrupt, when)
        self._release(when)
        self._drain_act(stop)

    def _present(
        self, watch: dict[str, Any], row: dict[str, Any], interrupt: bool, now: datetime
    ) -> None:
        """Announce a new notice, and interrupt with it when the user may be interrupted now."""
        shown = interrupt and not self._waits(watch, row, now) and self._claim(watch, row, now)
        unread = self._notice(self.public_item(row), shown, now)
        self._emit("inbox.changed", {"unread_count": unread})

    def _waits(self, watch: dict[str, Any], row: dict[str, Any], now: datetime) -> str:
        """Why a notice may not interrupt right now, or "" when it may."""
        level = self._settings().proactivity_level
        if self._halted or level == "off":
            return "stopped"
        if effective_level(watch["level"], level) not in ("suggest", "act"):
            return "inbox_only"
        if row["urgency"] != "urgent" and self._quiet_now(now):
            return "quiet_hours"
        return self._focus_busy() or ("agent_busy" if self._agent_busy() else "")

    def _claim(self, watch: dict[str, Any], row: dict[str, Any], now: datetime) -> bool:
        """Take the one right to show a notice. Reminders and notices the user snoozed skip the
        cooldown and the budget; anything else is counted once, when it is shown."""
        ordinary = watch["kind"] != "time"
        if ordinary and not row["pending_interrupt"]:
            state = self._store.get_state(watch["id"]) or {}
            waiting = self._store.offers_open() if self._confirm_shown else 0
            if self.gate.limits(state, now, shown=waiting):
                return False
        if self._confirm_shown:
            taken = self._store.offer_interrupt(row["id"], _iso(now), _iso(now - OFFER_AGAIN))
        elif row["pending_interrupt"]:
            taken = self._store.take_pending_interrupt(row["id"])
        else:
            taken = (
                row["status"] == "unread" and watch["status"] == "active"
                and watch["revision"] == row["watch_revision"]
            )  # fmt: skip
        if taken and ordinary:
            self._store.update_state(watch["id"], last_notified_at=_iso(now))
            if not self._confirm_shown:
                self.gate.delivered(Verdict("interrupt"), now, item_id=row["id"])
        return taken

    def _release(self, now: datetime, *, again: bool = False) -> None:
        """Show what had to wait: reminders, snoozes that ended and notices nobody confirmed.
        Each watch rings once, with its newest notice, and several at a time become one."""
        if self._halted or self._settings().proactivity_level == "off":
            return
        if not self._release_lock.acquire(blocking=False):
            return  # the other worker is doing it
        try:
            woken = self._store.wake_snoozes(_iso(now))
            if again:
                self._store.forget_offers()
            rows = self._store.pending_interrupts(_iso(now - OFFER_AGAIN))
            newest = {row["watch_id"]: row for row in rows}
            silent = [row["id"] for row in rows if newest[row["watch_id"]] is not row]
            ready = []
            for row in newest.values():
                watch = self._store.get_watch(row["watch_id"])
                if watch is None:
                    continue
                reason = self._waits(watch, row, now)
                if reason == "inbox_only":
                    silent.append(row["id"])  # raising the level later does not replay it
                elif not reason and self._claim(watch, row, now):
                    ready.append((watch, row))
            if silent:
                self._store.drop_pending(silent)
            if len(ready) == 1:
                self._notice(self.public_item(ready[0][1]), True, now)
            elif ready:
                self._notice(self._bundle(ready), True, now)
            elif woken:
                self._inbox_changed()
            if not self._quiet_now(now):
                self._release_quiet_bundle(now)
        finally:
            self._release_lock.release()

    @staticmethod
    def _bundle(ready: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
        ids = [row["id"] for _, row in ready]
        what = "reminders" if all(w["kind"] == "time" for w, _ in ready) else "updates"
        title = f"{len(ready)} {what} while you were away"
        summary = " · ".join(watch["name"] for watch, _ in ready)[:280]
        return {
            "id": canonical_hash("bundle", ids)[:32], "title": title, "summary": summary,
            "source_label": "While you were away", "source_kind": "spa", "status": "unread",
            "bundled": True, "bundled_count": len(ready), "item_ids": ids,
            "hud_title": title, "hud_subtitle": summary[:140],
        }  # fmt: skip

    def presented(self, item_ids: Any) -> dict[str, Any]:
        """The companion showed these notices: count each against the day's budget, once."""
        if not isinstance(item_ids, list) or not all(isinstance(i, str) for i in item_ids):
            raise ValueError("item_ids must be a list of notice ids")
        now = self._clock()
        rows = self._store.present_items(item_ids, _iso(now))
        for row in rows:
            watch = self._store.get_watch(row["watch_id"])
            if self._confirm_shown and watch is not None and watch["kind"] != "time":
                self.gate.delivered(Verdict("interrupt"), now, item_id=row["id"])
        return {"presented": [row["id"] for row in rows]}

    def redeliver(self) -> dict[str, Any]:
        """Hand over again whatever still waits, for a companion that just connected."""
        now = self._clock()
        self._release(now, again=True)
        return {"unread_count": self._store.unread_count(_iso(now))}

    def _skip_missed(self) -> None:
        """Start repeating reminders again from now. One that rings a single time is kept."""
        sensor, now = self._sensors["time"], self._clock()
        if not isinstance(sensor, ScheduleSensor):
            return
        for watch in self._store.list_watches("active"):
            if watch["kind"] != "time":
                continue
            state = self._store.get_state(watch["id"]) or {}
            try:
                if sensor.one_shot_at(watch["target"]) is not None:
                    continue
                if sensor.upcoming(watch["target"], state.get("cursor"), now)[0] > now:
                    continue
                _, start = self._start_schedule("time", watch["target"])
            except (TargetRefused, ValueError, KeyError, TypeError):
                continue  # the next check holds it and says why
            self._store.update_state(
                watch["id"], expected_revision=watch["revision"], require_active=True, **start
            )

    def _quiet_now(self, now: datetime) -> bool:
        s = self._settings()
        return s.quiet_hours_enabled and in_quiet_hours(now, s.quiet_hours_start, s.quiet_hours_end)

    def _notice(self, item: dict[str, Any], interrupt: bool, now: datetime) -> int:
        unread = self._store.unread_count(_iso(now))
        self._emit("notice.created", {"item": item, "interrupt": interrupt, "unread_count": unread})
        return unread

    def _release_quiet_bundle(self, now: datetime) -> None:
        released = self._store.release_quiet_items()
        count = len(released)
        if count >= 2:
            title = f"{count} updates while you were away"
            summary = "Open the inbox to see what changed."
            self._notice({
                "id": canonical_hash("quiet", released)[:32], "title": title, "summary": summary,
                "source_label": "Quiet hours summary", "source_kind": "spa",
                "bundled": True, "bundled_count": count,
                "item_ids": list(released),
                "hud_title": title, "hud_subtitle": summary,
            }, False, now)  # fmt: skip

    def _interval(self, watch: dict[str, Any], power: PowerStatus) -> int:
        seconds = max(int(watch["interval_s"]), FLOORS.get(watch["kind"], 60))
        stretched = power.on_battery and watch["kind"] != "time"
        return seconds * (BATTERY_STRETCH if stretched else 1)

    def _check(
        self,
        watch: dict[str, Any],
        state: dict[str, Any],
        now: datetime,
        power: PowerStatus,
        s: Settings,
        live: Callable[[], bool] = lambda: True,
    ) -> Delivery | None:
        """Read one source and record what changed. ``live`` turns False when the check was
        abandoned: what it found is thrown away."""

        def publishable() -> bool:
            return live() and not self._halted and self._settings().proactivity_level != "off"

        watch_id = watch["id"]
        sensor = self._sensors[watch["kind"]]
        stamps: WatchStatePatch = {
            "last_checked_at": _iso(now),
            "next_check_at": _iso(now + timedelta(seconds=self._interval(watch, power))),
        }
        try:
            if not isinstance(sensor, McpSensor):
                sensor.validate(watch["target"], watch["predicate"])
        except TargetRefused as exc:
            self._hold(watch, "target_not_allowed", str(exc))
            return None
        try:
            if isinstance(sensor, McpSensor):
                reading = sensor.check(
                    watch["target"], watch["predicate"], state.get("cursor"), now, watch=watch
                )
            else:
                reading = sensor.check(
                    watch["target"], watch["predicate"], state.get("cursor"), now
                )
        except TargetRefused as exc:
            self._hold(watch, "target_not_allowed", self._mask(str(exc)))
            return None
        except McpUnavailable as exc:
            errors = int(state.get("error_count") or 0) + 1
            retry_s = min(self._interval(watch, power), 15 * (2 ** min(errors - 1, 6)))
            tried: WatchStatePatch = {
                "last_checked_at": _iso(now),
                "next_check_at": _iso(now + timedelta(seconds=retry_s)),
                "error_count": errors,
            }
            if need := self._sign_in_needed(watch, exc.__cause__):
                with self._publish:
                    if publishable():
                        self._say_sign_in(watch, state, tried, now, *need)
                return None  # connecting again would not help: only the user can
            self._store.update_state(
                watch_id, expected_revision=watch["revision"], require_active=True, **tried
            )
            if errors >= 3:
                self._mcp_reconnect()
            return None
        except (SensorError, ToolFailed, OSError, ValueError) as exc:
            errors = int(state.get("error_count") or 0) + 1
            if not self._store.update_state(
                watch_id,
                expected_revision=watch["revision"],
                require_active=True,
                **{**stamps, "error_count": errors},
            ):
                return None
            if errors >= MAX_ERRORS:
                self._hold(watch, "errors", self._mask(str(exc))[:200])
            return None
        if isinstance(sensor, ScheduleSensor):
            upcoming = sensor.upcoming(watch["target"], reading.cursor, now)
            stamps["next_check_at"] = _iso(upcoming[0]) if upcoming else None
        progress: WatchStatePatch = {**stamps, "cursor": reading.cursor, "error_count": 0}
        if isinstance(sensor, McpSensor) and not self._mcp_live(watch):
            return None
        if not reading.changed:
            with self._publish:
                if publishable():
                    self._store.update_state(
                        watch_id,
                        expected_revision=watch["revision"],
                        require_active=True,
                        **{**progress, "consecutive_matches": 0},
                    )
            return None  # nothing changed: no event, no model, no lease
        level = effective_level(watch["level"], s.proactivity_level)
        analysis = self._store.analysis(watch_id) if watch["kind"] == "time" else None
        reminder = watch["kind"] == "time" and not analysis
        urgent = reminder and watch["predicate"].get("urgent") is True
        completed = reading.evidence.get("one_shot") is True and watch["kind"] == "time"
        verdict = self.gate.decide(
            state,
            reading.fingerprint,
            now=now,
            quiet=(s.quiet_hours_enabled, s.quiet_hours_start, s.quiet_hours_end),
            may_flap=watch["kind"] not in ("time", "mcp", "spa"),
            inbox_only=level == "notice",
            is_reminder=reminder,
            urgent=urgent,
        )
        if verdict.action == "drop":
            with self._publish:
                if publishable():
                    self._store.update_state(
                        watch_id,
                        expected_revision=watch["revision"],
                        require_active=True,
                        **progress,
                    )
            return None
        item: NewItem = {
            "fingerprint": reading.fingerprint,
            "title": reading.title[:200],
            "summary": reading.summary[:600],
            "source_label": reading.source_label[:80],
            "evidence": clip_strings(reading.evidence, 600),
            "urgency": "urgent" if urgent else "normal",
            "suggested_action": watch["instruction"] if level in ("suggest", "act") else "",
            "pending_interrupt": reminder and level != "notice",
            "held_quiet": "quiet_hours" in verdict.reasons,
            "wait_reason": ",".join(verdict.reasons),
        }
        if watch["kind"] == "mcp" and level == "suggest" and watch["predicate"]:
            item["evidence"]["invitation"] = True
        if analysis:
            item["evidence"] = {
                **item["evidence"],
                "scheduled_analysis": True,
                "analysis_pending": True,
            }
            item["title"] = watch["name"]
            item["summary"] = "Scheduled task pending."
        patch: WatchStatePatch = {
            **progress,
            "last_matched_at": _iso(now),
            "consecutive_matches": int(state.get("consecutive_matches") or 0) + 1,
        }
        pause_reason = "completed" if completed else verdict.pause_reason
        if pause_reason:
            patch["paused_reason"] = pause_reason
        if completed:
            patch["next_check_at"] = None
        triggers = self._act_triggers(reading) if level == "act" and self._on_item else None
        with self._publish:
            if not publishable():
                return None
            row = self._store.commit_check(
                watch_id, watch["revision"], state=patch, item=item, act_triggers=triggers
            )
        if row is None:
            return None  # the watch changed meanwhile, or this change was already in the inbox
        interrupt = verdict.action == "interrupt"
        self._audit.write(
            "watch_notice", watch_id=watch_id, item_id=row["id"], interrupt=interrupt,
            reasons=list(verdict.reasons),
        )  # fmt: skip
        if pause_reason:
            self._emit_status(watch_id, "paused", pause_reason)
        return row, interrupt

    def _sign_in_needed(
        self, watch: dict[str, Any], cause: BaseException | None
    ) -> tuple[McpServerSettings, bool] | None:
        """The service a failed read waits on, when only the user can let SPA back in, and
        whether it takes a key."""
        servers = self._settings().mcp_servers
        if isinstance(cause, SignInEnded):
            found = next((s for s in servers if s.id == cause.server_id), None)
            return None if found is None else (found, cause.key)
        # The connection was closed before this read, so there is no tool to ask.
        identity = next(
            (
                grant["server_identity"]
                for grant in self._store.list_read_grants()
                if grant["watch_id"] == watch["id"]
            ),
            None,
        )
        for server in servers:
            if server.enabled and server.identity() == identity:
                return (server, False) if self._mcp_signed_out(server.name) else None
        return None

    def _say_sign_in(
        self,
        watch: dict[str, Any],
        state: dict[str, Any],
        tried: WatchStatePatch,
        now: datetime,
        server: McpServerSettings,
        key: bool,
    ) -> None:
        """One notice for a service that needs the user, however many watches and runs meet it,
        until its sign-in or key is changed."""
        name = str(clip_strings(server.name, 60))
        item: NewItem = {
            "fingerprint": canonical_hash("sign-in", server.id, self._mcp_credentials(server)),
            "title": f"{name} did not accept its key"
            if key
            else f"{name} needs you to sign in again",
            "summary": f"The watch “{watch['name']}” could not read it. "
            + ("Check the key, " if key else "Sign in again, ")
            + "then check the watch.",
            "source_label": name,
            "evidence": {
                "outcome": "sign_in",
                "reconnect": {"server_id": server.id, "name": name},
                "key": key,
            },
        }
        row = self._store.commit_check(
            watch["id"],
            watch["revision"],
            # What the watch last saw stays: a notice about the sign-in is not a change.
            state={**tried, "last_fingerprint": state.get("last_fingerprint")},
            item=item,
            once=True,
        )
        if row is not None:
            self._audit.write("watch_notice", watch_id=watch["id"], item_id=row["id"])
            self._present(watch, row, False, now)

    @staticmethod
    def _act_triggers(reading: Reading) -> list[tuple[str, dict[str, Any]]]:
        files = reading.evidence.get("files")
        if not isinstance(files, list):
            return [(reading.fingerprint, reading.evidence)]
        shared = {
            k: v
            for k, v in reading.evidence.items()
            if k not in {"files", "file", "filename", "file_name", "name", "path", "rel"}
        }
        triggers = []
        for file in files[:MAX_FILES_PER_ACT_BATCH]:
            if not isinstance(file, dict):
                continue
            file_fingerprint = file.get("fingerprint")
            identity = file_fingerprint or (reading.fingerprint, file)
            triggers.append((canonical_hash("folder-file", identity), {**shared, **file}))
        return triggers

    def _drain_act(self, stop: threading.Event | None = None) -> None:
        on_item = self._on_item
        if on_item is None or not self._act_lock.acquire(blocking=False):
            return
        try:
            for item in self._store.pending_act(MAX_FILES_PER_ACT_BATCH):
                if (
                    self._halted
                    or self._agent_busy()
                    or self._settings().proactivity_level != "act"
                    or (stop is not None and stop.is_set())
                ):
                    break
                watch = self._store.get_watch(item["watch_id"])
                if watch is None or watch["revision"] != item["watch_revision"]:
                    continue
                try:
                    item["evidence"] = item.pop("act_evidence")
                    result = on_item(watch, item)
                except (OSError, RuntimeError, ValueError) as exc:
                    self._audit.write(
                        "watch_act_failed", watch_id=watch["id"], error=self._mask(str(exc))[:200]
                    )
                else:
                    if isinstance(result, dict) and result.get("deferred") is True:
                        break
                self._store.finish_act(watch["id"], item["act_fingerprint"], item["id"])
        finally:
            self._act_lock.release()

    def _hold(self, watch: dict[str, Any], reason: str, detail: str = "") -> None:
        watch_id = watch["id"]
        if not self._store.update_state(
            watch_id, expected_revision=watch["revision"], require_active=True, paused_reason=reason
        ):
            return
        self._audit.write("watch_held", watch_id=watch_id, reason=reason, detail=detail)
        self._emit_status(watch_id, "paused", reason)

    def _emit_status(self, watch_id: str, status: str, paused_reason: str | None = None) -> None:
        payload: dict[str, Any] = {"watch_id": watch_id, "status": status}
        if paused_reason:
            payload["paused_reason"] = paused_reason
        self._emit("watch.status", payload)

    # ---- the kill switch ---------------------------------------------------------------------
    def pause_all(self) -> None:
        """Stop every check now (the kill switch). Definitions stay as the user made them."""
        if self._halted:
            return
        with self._publish:  # a check that is running now reports nothing after this
            self._halted = True
        self._mcp_sensor.cancel()
        self._audit.write("watches_paused", by="kill_switch")
        active = self._store.list_watches("active")
        if active:
            for watch in active:
                self._emit_status(watch["id"], "paused", KILL_SWITCH)
        else:
            self._emit("watch.status", {"paused": True, "paused_reason": KILL_SWITCH})

    def resume_all(self) -> None:
        """Let checks run again after the kill switch."""
        if not self._halted:
            return
        self._halted = False
        self._audit.write("watches_resumed", by="user")
        active = self._store.list_watches("active")
        self._emit("watch.status", {"paused": False})
        for watch in active:
            state = self._store.get_state(watch["id"]) or {}
            if not state.get("paused_reason"):
                self._emit_status(watch["id"], "active")

    # ---- what the user does ------------------------------------------------------------------
    def _validated(
        self,
        kind: Any,
        target: Any,
        predicate: Any,
        *,
        mcp_candidate_only: bool = False,
        defer_network: bool = False,
    ) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown watch kind {kind!r}")
        if not isinstance(target, dict) or not isinstance(predicate, dict):
            raise ValueError("target and predicate must be objects")
        try:
            json.dumps([target, predicate], allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("target and predicate must be plain JSON") from exc
        for name, value, wanted in (
            ("recursive", target.get("recursive"), bool),
            ("ignore_noise", predicate.get("ignore_noise"), bool),
            ("label", target.get("label"), str),
            ("glob", predicate.get("glob"), str),
            ("routine", predicate.get("routine"), list),
        ):
            if value is not None and not isinstance(value, wanted):
                raise ValueError(f"{name} has the wrong type")
        try:
            sensor = self._sensors[kind]
            if kind == "mcp" and mcp_candidate_only:
                self._mcp_sensor.candidate(target)
            elif kind == "page" and defer_network and isinstance(sensor, PageSensor):
                sensor.validate_syntax(target, predicate)
            else:
                sensor.validate(target, predicate)
        except TargetRefused as exc:
            raise ValueError(str(exc)) from exc

    @staticmethod
    def _check_fields(
        kind: Any, target: Any, predicate: Any, known: dict[str, Any] | None = None
    ) -> None:
        """Refuse anything the kind does not use. ``known`` is the stored definition: an older one
        may keep the fields it already has."""
        for given, fields, part in (
            (target, TARGET_FIELDS, "target"), (predicate, PREDICATE_FIELDS, "predicate"),
        ):  # fmt: skip
            if not isinstance(given, dict) or kind not in KINDS:
                continue  # refused with its own message
            allowed = fields[kind] | set((known or {}).get(part, {}))
            if part == "predicate":
                allowed.add("routine")
            extra = sorted(str(key) for key in given if key not in allowed)
            if extra:
                raise ValueError(f"A {kind} automation has no option {extra[0]!r}.")

    @staticmethod
    def _check_text(params: dict[str, Any]) -> None:
        for name in ("name", "instruction"):
            if params.get(name) is not None and not isinstance(params[name], str):
                raise ValueError(f"{name} must be text")

    def _start_schedule(
        self, kind: Any, target: dict[str, Any]
    ) -> tuple[dict[str, Any], WatchStatePatch]:
        """Start a time watch's schedule now: the target to store and where it begins."""
        sensor = self._sensors.get(str(kind))
        if not isinstance(sensor, ScheduleSensor):
            return target, {}
        now = self._clock()
        try:
            target, cursor = sensor.activate(target, now)
            due = sensor.upcoming(target, cursor, now)
        except TargetRefused as exc:
            raise ValueError(str(exc)) from exc
        return target, {"cursor": cursor, "next_check_at": _iso(due[0]) if due else None}

    def _reschedule(
        self, current: dict[str, Any], kind: Any, target: dict[str, Any]
    ) -> tuple[dict[str, Any], WatchStatePatch]:
        """Start a new schedule when the edit changed it; a new label keeps the next ring."""
        if kind != "time" or (
            current["kind"] == "time" and schedule_of(target) == schedule_of(current["target"])
        ):
            return target, {}
        return self._start_schedule(kind, target)

    def _timing(self, watch: dict[str, Any], state: dict[str, Any], held: Any) -> dict[str, Any]:
        """When a time watch rings next. A proposal shows what approving it now would start."""
        sensor = self._sensors.get(watch["kind"])
        if not isinstance(sensor, ScheduleSensor):
            return {}
        now = self._clock()
        target, cursor = watch["target"], state.get("cursor")
        due: list[datetime] = []
        try:
            if watch["status"] == "proposed":
                target, cursor = sensor.activate(target, now)
            if watch["status"] != "paused" and not held:
                due = sensor.upcoming(target, cursor, now, 3)
        except (TargetRefused, ValueError, KeyError, TypeError, OverflowError):
            due = []
        occurrences = [moment.astimezone(UTC).isoformat() for moment in due]
        return {
            "next_due_at": occurrences[0] if occurrences else None,
            "next_occurrences": occurrences,
            "time_zone": f"UTC{now.astimezone().isoformat()[-6:]}",
        }

    @staticmethod
    def source_limits() -> dict[str, dict[str, Any]]:
        """How often each kind is really checked, for the forms that offer a pace."""
        battery = {"time": "exact", "page": "waits"}
        return {
            kind: {
                "default_s": DEFAULT_INTERVALS[kind],
                "minimum_s": FLOORS[kind],
                "maximum_s": MAX_INTERVAL_S,
                "battery": battery.get(kind, "stretched"),
                "battery_multiplier": 1 if kind == "time" else BATTERY_STRETCH,
            }
            for kind in KINDS
        }

    @staticmethod
    def _interval_of(kind: str, value: Any) -> int:
        if value is None:
            return DEFAULT_INTERVALS[kind]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError("interval_s must be a positive number of seconds")
        return max(FLOORS[kind], min(value, MAX_INTERVAL_S))

    def _review_details(self, watch: dict[str, Any]) -> dict[str, Any]:
        if watch["status"] != "proposed":
            return {}
        review = self._store.review(watch["id"]) or {}
        details: dict[str, Any] = {
            "review_token": canonical_hash(watch),
            "review_chat": review.get("chat_id"),
            "source_task_id": review.get("task_id"),
            "global_level": self._settings().proactivity_level,
            "globally_paused": self._halted,
        }
        if watch["kind"] == "mcp":
            details["mcp_approval"] = self.mcp_approval_preview(watch)
        if review.get("replaces"):
            before = self._store.get_watch(review["replaces"])
            if not before or canonical_hash(before) != review["original_hash"]:
                details["review_error"] = "The original automation changed. Request a fresh edit."
            else:
                details["before"] = self.describe(before)
        return details

    def describe(self, watch: dict[str, Any]) -> dict[str, Any]:
        analysis = self._store.analysis(watch["id"]) if watch["kind"] == "time" else None
        state = self._store.get_state(watch["id"]) or {}
        paused_reason = state.get("paused_reason")
        if self._halted and watch["status"] == "active":
            paused_reason = KILL_SWITCH
        return {
            **watch,
            "enabled": watch["status"] == "active",
            "proposed": watch["status"] == "proposed",
            **self._review_details(watch),
            **(
                {"analysis": analysis["spec"], "global_level": self._settings().proactivity_level}
                if analysis
                else {}
            ),
            "effective_level": effective_level(watch["level"], self._settings().proactivity_level),
            "paused_reason": paused_reason,
            "lifecycle": lifecycle(watch, paused_reason),
            "has_routine": bool(watch["predicate"].get("routine")),
            "schedule": self.schedule_note(watch),
            **self._timing(watch, state, paused_reason),
            "last_checked_at": state.get("last_checked_at"),
            "next_check_at": state.get("next_check_at"),
            "last_matched_at": state.get("last_matched_at"),
            "error_count": state.get("error_count", 0),
            "consecutive_dismissals": state.get("consecutive_dismissals", 0),
            "metrics": {k: state.get(k, 0) for k in ("opens", "dismissals", "snoozes")},
        }

    def list(self, status: str | None = None) -> dict[str, Any]:
        if status not in (None, "active", "paused", "proposed"):
            raise ValueError(f"unknown watch status {status!r}")
        watches = self._store.list_watches(status)  # type: ignore[arg-type]
        return {
            "watches": [self.describe(w) for w in watches],
            "halted": self._halted,
            "paused": self._halted,
            "proactivity_level": self._settings().proactivity_level,
        }

    def summary(self) -> dict[str, Any]:
        """Compact state snapshot for ``state.get`` (ADR-0013, ADR-0060)."""
        active = any(w["status"] == "active" for w in self._store.list_watches("active"))
        return {
            "active": active,
            "paused": self._halted,
            "proactivity_level": self._settings().proactivity_level,
            "unread_count": self._store.unread_count(),
        }

    def get(self, watch_id: str) -> dict[str, Any]:
        watch = self._store.get_watch(watch_id)
        if watch is None:
            raise ValueError("That watch no longer exists.")
        return watch

    def sources(self) -> dict[str, Any]:
        """Describe locally available inputs without connecting or polling."""
        return {
            "sources": [
                {"kind": kind, **limits}
                for kind, limits in self.source_limits().items()
                if kind in self._sensors
            ],
            "events": ["task_failed", "task_stopped", "task_waiting", "task_unsure"],
            "folders": list(self._settings().allowed_folders),
            "tools": self.mcp_tools()["tools"],
        }

    def preview(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            return self.create(params, status="proposed", preview=True)
        except (ValueError, ToolFailed) as exc:
            return {
                "ok": False,
                "code": "invalid_definition",
                "field": "target",
                "hint": self._mask(str(exc)),
                "ask_user": True,
            }

    def create(
        self,
        params: dict[str, Any],
        *,
        status: str = "active",
        preview: bool = False,
        review: tuple[str, str, str | None, str | None] | None = None,
    ) -> dict[str, Any]:
        in_use, finished = self._store.capacity()
        if not preview and in_use >= MAX_WATCHES:
            raise ValueError(f"SPA keeps at most {MAX_WATCHES} watches.")
        if not preview and finished >= MAX_FINISHED:
            raise ValueError("Remove some finished reminders first.")
        kind = params.get("kind")
        self._check_text(params)
        if preview or review is not None or params.get("status") == "proposed":
            # Nobody has seen this definition yet, so it carries only what the review shows.
            hidden = sorted(params.keys() - PROPOSAL_FIELDS)
            for part in (params.get("predicate"), params.get("condition")):
                if isinstance(part, dict) and "routine" in part:
                    hidden.append("routine")
            if hidden:
                raise ValueError(f"A proposal cannot include {hidden[0]!r}.")
        if params.get("status") == "proposed":
            status = "proposed"
        raw_target = params.get("target", {})
        if isinstance(raw_target, str):
            key_for = {"folder": "path", "page": "url", "time": "at", "mcp": "tool", "spa": "event"}
            target = {key_for.get(str(kind), "value"): raw_target.strip()}
        else:
            target = raw_target
        name = str(params.get("name") or "").strip()[:80] or f"{kind} watch"
        if kind == "time" and isinstance(target, dict):
            target = self._schedule_target(target)
            if params.get("name") and "label" not in target:
                target = {**target, "label": name}
        predicate = params.get("predicate", {})
        condition = params.get("condition")
        if condition is not None and not isinstance(condition, (str, dict)):
            raise ValueError("condition must be text or a predicate object")
        if isinstance(predicate, dict) and isinstance(condition, dict):
            predicate = {**condition, **predicate}
        elif isinstance(condition, str) and condition.strip() and isinstance(predicate, dict):
            condition = condition.strip()
            if kind == "folder" and isinstance(target, dict):
                predicate = {"glob": target.get("glob", condition), **predicate}
            else:
                predicate = {"contains": condition, **predicate}
        if (
            kind == "folder"
            and isinstance(target, dict)
            and isinstance(predicate, dict)
            and "glob" in predicate
        ):
            target = {**target, "glob": predicate["glob"]}
        grant_requested = (
            kind == "mcp" and status != "proposed" and params.get("grant_mcp_read") is True
        )
        self._check_fields(kind, target, predicate)
        self._validated(
            kind,
            target,
            predicate,
            mcp_candidate_only=grant_requested or status == "proposed",
            defer_network=status == "proposed",
        )
        # Refuses a time that has passed. A proposal's delay and interval count from its approval.
        started, schedule = self._start_schedule(kind, target)
        target = target if status == "proposed" else started
        grant = None
        # "Inbox only" silences a reminder too, so one nobody chose a level for may ring.
        rings = kind == "time" and params.get("analysis") is None
        level = params.get("level", "suggest" if rings else "notice")
        interval = self._check_interval(str(kind), params.get("interval_s"))
        if kind == "mcp" and (grant_requested or self._sensors[kind] is self._mcp_sensor):
            selected, arguments = self._mcp_sensor.candidate(target)
            target = {"tool": selected.permission_key or selected.name, "arguments": arguments}
            if preview:
                operation = self._mcp_sensor.verified_operation(selected)
                self._mcp_sensor.validate_rules(operation.contract.feed, predicate, arguments)
            if status != "proposed" and not grant_requested:
                raise ValueError("Approve the fixed MCP read grant for this automation.")
            if grant_requested:
                operation = self._mcp_sensor.verified_operation(selected)
                draft = {
                    "target": target,
                    "predicate": predicate,
                    "interval_s": interval,
                    "level": level,
                }
                self._mcp_sensor.validate_rules(operation.contract.feed, predicate, arguments)
                grant = uuid.uuid4().hex, read_grant(selected, arguments, operation, draft)
        if level not in LEVELS:
            raise ValueError(f"unknown level {level!r}")
        if level == "act":
            raise ValueError("A watch reaches Act only after its routine's rehearsal is approved.")
        analysis = params.get("analysis")
        if analysis is not None:
            if (
                not review
                or status != "proposed"
                or kind != "time"
                or level != "notice"
                or predicate
                or review[2]
                or not isinstance(analysis, dict)
                or set(analysis) - {"objective", "input_file", "report_folder"}
                or not isinstance(analysis.get("objective"), str)
                or not analysis["objective"].strip()
                or len(analysis["objective"]) > 500
                or int(target.get("every_s", 3600)) < 3600
            ):
                raise ValueError("Use a clear local analysis objective, at most once an hour.")
            for field in ("input_file", "report_folder"):
                if field in analysis:
                    value = analysis[field]
                    if not isinstance(value, str) or not Path(value).is_absolute():
                        raise ValueError(f"Provide an absolute path for {field}.")
        if preview:
            definition = {
                "kind": kind,
                "name": name,
                "target": target,
                "predicate": predicate,
                "interval_s": interval,
                "level": level,
            }
            dates: list[datetime] = []
            sensor = self._sensors[str(kind)]
            if isinstance(sensor, ScheduleSensor):
                dates = sensor.upcoming(started, schedule.get("cursor"), self._clock(), 3)
            return {
                "ok": True,
                "description": self.schedule_note(definition) or self._details(definition),
                "effective_level": effective_level(level, self._settings().proactivity_level),
                "next": [_iso(date) for date in dates],
                "interval_s": interval if kind != "time" else None,
                "egress": self.egress_preview(definition),
                "paused": self._halted,
            }
        watch = self._store.create_watch(
            name=name,
            kind=cast(WatchKind, kind),
            target=target,
            predicate=predicate,
            interval_s=interval,
            level=level,
            status=status,  # type: ignore[arg-type]
            instruction=str(params.get("instruction") or "")[:1000],
            review=review,
            analysis=analysis,
            read_grant=grant,
            state=None if status == "proposed" else schedule,
        )
        if grant is not None:
            self._audit_grant("mcp_read_grant_created", {**grant[1], "id": grant[0]}, watch["id"])
        self._audit.write("watch_created", watch_id=watch["id"], watch_kind=kind, status=status)
        self._emit_status(watch["id"], status)
        described = self.describe(watch)
        if status == "proposed":
            self._emit("watch.proposed", {"watch": described})
            self._inbox_changed()
        return described

    def _schedule_target(self, target: dict[str, Any]) -> dict[str, Any]:
        """Turn the minute forms a model or a person writes into the stored schedule keys."""
        given = [k for k in ("in_minutes", "every_minutes") if k in target]
        if not given:
            return target
        if len(given) > 1 or {"at", "once_at", "every_s"} & target.keys():
            raise ValueError(f"Use {given[0]} on its own to schedule a reminder.")
        key = given[0]
        minutes = target[key]
        if type(minutes) not in (int, float) or not minutes > 0:
            raise ValueError(f"{key} must be a positive number.")
        if key == "in_minutes":
            return target  # it counts from activation, see ``_start_schedule``
        if minutes * 60 > MAX_INTERVAL_S:
            raise ValueError("A repeating reminder can be at most a week apart.")
        rest = {k: v for k, v in target.items() if k != key}
        return {**rest, "every_s": round(minutes * 60)}

    @classmethod
    def _check_interval(cls, kind: str, value: Any) -> int:
        """How often a watch is checked. Looking at the clock costs nothing, so a longer interval
        never makes a reminder late."""
        interval = cls._interval_of(kind, value)
        return min(interval, DEFAULT_INTERVALS[kind]) if kind == "time" else interval

    def schedule_note(self, watch: dict[str, Any]) -> str:
        """The plain-words schedule of a time watch, and whether quiet hours hold it."""
        if watch["kind"] != "time":
            return ""
        words = describe_schedule(watch["target"])
        settings = self._settings()
        if settings.quiet_hours_enabled and watch["predicate"].get("urgent") is not True:
            words += (
                f" Quiet hours ({settings.quiet_hours_start} to {settings.quiet_hours_end}) hold "
                "it in the inbox until they end, unless the reminder is marked urgent."
            )
        return words

    def propose(self, params: dict[str, Any]) -> dict[str, Any]:
        chat_id, task_id = self._review_origin()
        original = None
        if params.get("replaces"):
            original = self.get(self.find(params["replaces"])["id"])
            if params.get("original") != {**original, "details": self._details(original)}:
                raise ValueError("The automation changed. List it again.")
            if (
                self._store.analysis(original["id"])
                or original["status"] == "proposed"
                or original["kind"] != params["kind"]
                or original["predicate"].get("routine")
            ):
                raise ValueError(
                    "Edit that source or routine in Settings and review its permissions."
                )
        review = (
            chat_id,
            task_id,
            original["id"] if original else None,
            canonical_hash(original) if original else None,
        )
        watch = self.create(params, status="proposed", review=review)
        self._audit.write("watch_proposed_by_chat", watch_id=watch["id"], watch_kind=watch["kind"])
        return {**watch, "egress": self.egress_preview(watch)}

    def decline_proposal(self, watch_id: str, token: str) -> dict[str, bool]:
        self._store.discard_proposal(watch_id, token)
        self._audit.write("watch_proposal_declined", watch_id=watch_id)
        self._emit_status(watch_id, "deleted")
        self._inbox_changed()
        return {"declined": True}

    def approve_analysis(
        self, watch: dict[str, Any], token: str, bind: Callable[[dict[str, Any]], str]
    ) -> dict[str, Any]:
        target, schedule = self._start_schedule(watch["kind"], watch["target"])
        scope = bind({**watch, "target": target})
        approved = self._store.activate_analysis(
            watch["id"], token, scope, target=target, state=schedule
        )
        self._audit.write("scheduled_analysis_approved", watch_id=watch["id"])
        self._emit_status(watch["id"], "active")
        self._inbox_changed()
        return self.describe(approved)

    def accept_edit(self, proposal: dict[str, Any], level: str, token: str) -> dict[str, Any]:
        review = self._store.review(proposal["id"])
        if not review or not review["replaces"] or level not in ("notice", "suggest"):
            raise ValueError("Review the proposed change again.")
        watch_id = review["replaces"]
        original = self.get(watch_id)
        if (
            proposal["kind"] != original["kind"]
            or proposal["kind"] == "mcp"
            or proposal["predicate"].get("routine")
        ):
            raise ValueError("This change needs a new review.")
        self._validated(proposal["kind"], proposal["target"], proposal["predicate"])
        target, schedule = self._reschedule(original, proposal["kind"], proposal["target"])
        result = self._store.update_watch(
            watch_id,
            consume_review=(proposal["id"], token),
            on_reset=schedule,
            name=proposal["name"],
            target=target,
            predicate=proposal["predicate"],
            instruction=proposal["instruction"],
            level=level,  # type: ignore[arg-type]
            interval_s=proposal["interval_s"],
        )
        if result is None:
            raise ValueError("The original automation no longer exists.")
        self._audit.write("watch_edit_approved", watch_id=watch_id)
        self._emit_status(proposal["id"], "deleted")
        self._emit_status(watch_id, result["status"])
        self._inbox_changed()
        return self.describe(result)

    def _conflict(self, watch_id: str) -> WatchConflict:
        """The refusal for an answer to an older copy, with what the watch is now."""
        current = self._store.get_watch(watch_id)
        if current is None:
            return WatchConflict("That watch no longer exists.")
        return WatchConflict(
            f"The watch changed since it was shown. It is now {current['name']!r}: "
            f"{self._details(current).rstrip('.')}. Review it again.",
            self.describe(current),
        )

    def update(
        self,
        watch_id: str,
        params: dict[str, Any],
        *,
        bind_analysis: Callable[[dict[str, Any], dict[str, str]], str] | None = None,
    ) -> dict[str, Any]:
        """Change a watch in one step. ``expected_version`` is the ``version`` the user was shown;
        without it the change still applies only to the copy it was worked out from."""
        current = self.get(watch_id)
        version = _number(params.get("expected_version"), "expected_version")
        revision = _number(params.get("revision"), "revision")
        if version not in (None, current["version"]) or revision not in (None, current["revision"]):
            raise self._conflict(watch_id)
        self._check_text(params)
        proposed = current["status"] == "proposed"
        unexpected = params.keys() - {
            "id",
            "watch_id",
            "expected_version",
            "revision",
            "name",
            "kind",
            "target",
            "predicate",
            "instruction",
            "level",
            "enabled",
            "interval_s",
            "review_mcp",
            "allow_local_task",
        }
        if unexpected:
            raise ValueError(f"Unknown automation edit field: {min(unexpected)}")
        for key in ("enabled", "review_mcp", "allow_local_task"):
            if key in params and not isinstance(params[key], bool):
                raise ValueError(f"{key} must be true or false")
        enabled = params.get("enabled")
        if proposed and enabled is not None:
            raise ValueError("Approve or discard the proposed watch first.")
        if current["kind"] == "mcp" and not proposed and params.get("review_mcp") is True:
            if version is None or current["predicate"].get("routine"):
                raise ValueError("Review the current connected automation before changing it.")
            fields = {
                key: params.get(key, current[key])
                for key in (
                    "name",
                    "kind",
                    "target",
                    "predicate",
                    "interval_s",
                    "level",
                    "instruction",
                )
            }
            if fields["kind"] != "mcp":
                raise ValueError("Choose a connected read.")
            return self.create(
                fields, status="proposed", review=("", "", watch_id, canonical_hash(current))
            )
        changes: WatchPatch = {}
        schedule: WatchStatePatch = {}
        if "name" in params:
            changes["name"] = str(params["name"] or "").strip()[:80] or current["name"]
        kind = params.get("kind", current["kind"])
        target = params.get("target", current["target"])
        predicate = params.get("predicate", current["predicate"])
        if {"kind", "target", "predicate"} & params.keys():
            if kind == "time" and isinstance(target, dict):
                target = self._schedule_target(target)
            known = current if kind == current["kind"] else None
            self._check_fields(kind, target, predicate, known)
            self._validated(kind, target, predicate, mcp_candidate_only=proposed)
            if proposed and predicate.get("routine") != current["predicate"].get("routine"):
                raise ValueError("A proposal's routine changes only in the routine editor.")
            if kind == "mcp" and self._sensors[kind] is self._mcp_sensor:
                selected, arguments = self._mcp_sensor.candidate(target)
                target = {"tool": selected.permission_key or selected.name, "arguments": arguments}
            started, schedule = self._reschedule(current, kind, target)
            if proposed:
                schedule = {}
            else:
                target = started
            changes.update(kind=kind, target=target, predicate=predicate)
        elif (
            "name" in changes
            and kind == "time"
            and current["target"].get("label") == current["name"]
        ):
            changes["target"] = {**current["target"], "label": changes["name"]}
        if "interval_s" in params or "target" in params:
            changes["interval_s"] = self._check_interval(
                str(kind), params.get("interval_s", current["interval_s"])
            )
        if "level" in params:
            if params["level"] not in LEVELS:
                raise ValueError(f"unknown level {params['level']!r}")
            if params["level"] == "act" and current["level"] != "act":
                raise ValueError("Use the rehearsal to approve Act for a watch.")
            changes["level"] = params["level"]
        if "instruction" in params:
            changes["instruction"] = str(params["instruction"] or "")[:1000]
        scope = None
        task = self._store.analysis(watch_id)
        if task:
            if kind != "time" or predicate or changes.get("level", current["level"]) != "notice":
                raise ValueError("Local tasks require a quiet time trigger without extra actions.")
            if target.get("every_s", 3600) < 3600:
                raise ValueError("A scheduled local task can run at most once an hour.")
            if not proposed and schedule:
                if not bind_analysis or version is None:
                    raise ValueError("Review the local task permissions before rescheduling.")
                scope = bind_analysis({**current, **changes}, task["spec"])
            elif not schedule and "name" in changes:
                # A display label is outside the task's authorized schedule.
                changes.pop("target", None)
        edited = sorted(changes)
        progress: WatchStatePatch = {}
        if enabled is not None:
            progress = self._switch(current, enabled, changes, schedule)
        # The store drops Act to Suggest when what the watch does changed (ADR-0061).
        updated = self._store.update_watch(
            watch_id, expected_version=current["version"], expected_revision=current["revision"],
            state=progress, on_reset=schedule, analysis_scope=scope, **changes,
        )  # fmt: skip
        if updated is None:
            raise self._conflict(watch_id)
        if current["kind"] == "mcp" and (
            updated["kind"] != "mcp" or watch_scope(current) != watch_scope(updated)
        ):
            self._invalidate_changed_watch_grants(updated)
        if edited or enabled is None:
            self._audit.write("watch_updated", watch_id=watch_id, fields=edited)
        if updated["version"] != current["version"] or progress:
            self._emit(
                "watch.status",
                {
                    "watch_id": watch_id,
                    "status": updated["status"],
                    "revision": updated["revision"],
                    **({"paused_reason": "user"} if enabled is False else {}),
                },
            )
        if enabled is not None:
            self._audit.write("watch_resumed" if enabled else "watch_paused", watch_id=watch_id)
        if task and updated["revision"] != current["revision"]:
            self._inbox_changed()
        return self.describe(updated)

    def _switch(
        self,
        current: dict[str, Any],
        enabled: bool,
        changes: WatchPatch,
        schedule: WatchStatePatch,
    ) -> WatchStatePatch:
        """Pause or resume as part of an edit. A pause keeps a hold. A resume lifts one only after
        checking its cause again, and never brings back a reminder that has fired."""
        if not enabled:
            if current["status"] != "paused":
                changes["status"] = "paused"
            return {}
        held = (self._store.get_state(current["id"]) or {}).get("paused_reason")
        if held == "completed" and not schedule:
            raise ValueError("This reminder has fired. Change its time to schedule it again.")
        if current["status"] == "active" and not held:
            return {}
        after = {**current, **changes}
        if after["kind"] == "mcp":
            self._require_grant(after)
        else:
            self._validated(
                after["kind"], after["target"], after["predicate"],
                defer_network=held != "target_not_allowed",
            )  # fmt: skip
        if current["status"] != "active":
            changes["status"] = "active"
            if not schedule:  # a repeat counts a full interval from here
                _, schedule = self._start_schedule(after["kind"], after["target"])
        lifted: WatchStatePatch = {
            "paused_reason": None, "consecutive_matches": 0, "error_count": 0,
        }  # fmt: skip
        return {**schedule, **lifted}

    def _require_grant(self, watch: dict[str, Any]) -> None:
        try:
            self._mcp_sensor.require_grant(watch)
        except TargetRefused as exc:
            raise ValueError(str(exc)) from exc

    def approve_act(
        self, watch_id: str, revision: int | None = None, dry_run_hash: str | None = None
    ) -> dict[str, Any]:
        """Raise a watch to Act after the user approved its staged rehearsal."""
        held = (self._store.get_state(watch_id) or {}).get("paused_reason")
        if self.get(watch_id)["status"] != "active" or held:
            raise ValueError("This automation is not running. Resume it, then approve Act.")
        updated = self._store.approve_act(watch_id, revision=revision, dry_run_hash=dry_run_hash)
        if updated is None:
            raise ValueError("The watch changed since the rehearsal. Rehearse it again.")
        self._audit.write("watch_act_approved", watch_id=watch_id)
        self._emit_status(watch_id, updated["status"])
        return self.describe(updated)

    def save_routine(
        self, watch_id: str, steps: Any, *, expected_version: int | None = None
    ) -> dict[str, Any]:
        watch = self.get(watch_id)
        if self._store.analysis(watch_id):
            raise ValueError("A local analysis task cannot also run a routine.")
        if _number(expected_version, "expected_version") not in (None, watch["version"]):
            raise self._conflict(watch_id)
        updated = self._store.update_watch(
            watch_id, expected_version=watch["version"], save_routine=True,
            predicate={**watch["predicate"], "routine": validate_routine(steps)},
        )  # fmt: skip
        if updated is None:
            raise self._conflict(watch_id)
        self._audit.write("watch_routine_saved", watch_id=watch_id, revision=updated["revision"])
        self._emit_status(watch_id, updated["status"])
        self._inbox_changed()
        return self.describe(updated)

    def rehearsal_evidence(self, watch: dict[str, Any]) -> tuple[dict[str, Any], Path | None]:
        evidence = self._store.latest_evidence(watch["id"])
        if evidence is not None:
            return first_file_evidence(evidence), None
        if watch["kind"] != "folder":
            return {}, None
        sample = Path(watch["target"]["path"]).expanduser() / "sample.pdf"
        return {
            "filename": sample.name, "file": str(sample), "path": str(sample), "rel": sample.name,
        }, sample  # fmt: skip

    def approve_proposal(
        self, watch_id: str, level: str | None = None, *, expected_version: int | None = None
    ) -> dict[str, Any]:
        """Start a proposed watch. Without ``level`` it keeps the delivery it was proposed with."""
        watch = self.get(watch_id)
        if watch["status"] != "proposed":
            raise ValueError("That watch is not waiting for approval.")
        if _number(expected_version, "expected_version") not in (None, watch["version"]):
            raise self._conflict(watch_id)
        if (self._store.review(watch_id) or {}).get("replaces"):
            raise ValueError("Review this change against the original automation.")
        if self._store.analysis(watch_id) is not None:
            raise ValueError("Review the local task and its wake permission.")
        if level is None:
            level = "suggest" if watch["level"] == "suggest" else "notice"
        if level not in ("notice", "suggest"):
            raise ValueError("A proposed watch starts at Notice or Suggest.")
        if watch["kind"] == "mcp":
            self._require_grant({**watch, "level": level})
        else:
            self._validated(watch["kind"], watch["target"], watch["predicate"], defer_network=True)
        target, schedule = self._start_schedule(watch["kind"], watch["target"])
        updated = self._store.update_watch(
            watch_id, expected_version=watch["version"], approve=True, state=schedule,
            status="active", level=cast(WatchLevel, level), target=target,
        )  # fmt: skip
        if updated is None:
            raise self._conflict(watch_id)
        self._audit.write("watch_proposal_approved", watch_id=watch_id, level=level)
        self._emit_status(watch_id, "active")
        return self.describe(updated)

    @staticmethod
    def _id_length(watches: list[dict[str, Any]]) -> int:
        """How much of an id tells every watch apart."""
        length = SHORT_ID
        while length < 32 and len({w["id"][:length] for w in watches}) < len(watches):
            length += 4
        return length

    def overview(self) -> list[dict[str, Any]]:
        """Every watch in the short form the chat tools use, oldest first."""
        watches = self._store.list_watches()
        length = self._id_length(watches)
        shown = []
        for w in reversed(watches):
            held = (self._store.get_state(w["id"]) or {}).get("paused_reason")
            if self._halted and not held:
                held = KILL_SWITCH
            due = None
            if w["status"] == "active":
                due = self._timing(w, self._store.get_state(w["id"]) or {}, held).get("next_due_at")
            row = {
                "id": w["id"][:length],
                "name": w["name"],
                "kind": w["kind"],
                "details": self._details(w),
                "status": lifecycle(w, held),
                "created": self._local_time(w["created_at"]),
            }
            if due:
                row["next"] = self._local_time(due)
            shown.append(row)
        return shown

    @staticmethod
    def _local_time(stamp: str) -> str:
        return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")

    def _details(self, watch: dict[str, Any]) -> str:
        if watch["kind"] == "time":
            return describe_schedule(watch["target"])
        target = watch["target"]
        key = {"folder": "path", "page": "url", "spa": "event", "mcp": "tool"}[watch["kind"]]
        label = str(target.get(key, ""))
        if target.get("glob"):
            label += f" · {target['glob']}"
        if watch["predicate"].get("contains"):
            label += f" · contains {watch['predicate']['contains']}"
        return self._mask(label)[:300]

    def find(self, wanted: str) -> dict[str, Any]:
        """The one watch an id (or its start) or an exact name means; never a guess."""
        wanted = wanted.strip()
        watches = self._store.list_watches()
        # An id and a name that fit different watches are as unclear as two equal names.
        matches = [w for w in watches if w["id"] == wanted] or [
            w
            for w in watches
            if w["name"] == wanted or (len(wanted) >= SHORT_ID and w["id"].startswith(wanted))
        ]
        matches = matches or [w for w in watches if w["name"].casefold() == wanted.casefold()]
        if len(matches) == 1:
            found = matches[0]
            return {**found, "details": self._details(found)}
        ids = {w["id"][: self._id_length(watches)] for w in matches or watches}
        choices = json.dumps([w for w in self.overview() if w["id"] in ids], ensure_ascii=False)
        if matches:
            raise ValueError(f"Several watches have that name. Use the id of one: {choices}")
        if not watches:
            raise ValueError("There are no watches or reminders to remove.")
        raise ValueError(f"No watch matches {wanted!r}. Use the id of one of these: {choices}")

    def remove(
        self, watch_id: str, revision: int | None = None, *, expected_version: int | None = None
    ) -> None:
        """Remove the watch the user approved, if it is still the one they were shown."""
        self.get(watch_id)
        self.delete(watch_id, expected_version=expected_version, expected_revision=revision)

    def delete(
        self,
        watch_id: str,
        *,
        expected_version: int | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """``expected_version`` is the ``version`` the user was shown: a watch that changed since,
        even only its name, is not removed."""
        version = _number(expected_version, "expected_version")
        revision = _number(expected_revision, "revision")
        with self._mcp_access_lock:
            grants = [g for g in self._store.list_read_grants() if g["watch_id"] == watch_id]
            try:
                deleted = self._store.delete_watch(
                    watch_id, expected_version=version, expected_revision=revision
                )
            except WatchConflict:
                raise self._conflict(watch_id) from None
        if deleted:
            for grant in grants:
                self._mcp_sensor.cancel(grant["id"])
                self._audit_grant("mcp_read_grant_revoked", grant, watch_id)
            self._audit.write("watch_deleted", watch_id=watch_id)
            unread = self._store.unread_count()
            self._emit("inbox.changed", {"unread_count": unread})
        return {"deleted": deleted}

    def set_paused_all(self, paused: bool) -> dict[str, Any]:
        """Pause or resume every check at once (the kill switch, or its end)."""
        if paused:
            self.pause_all()
        else:
            self.resume_all()
        return {"halted": self._halted}

    def set_paused(
        self, watch_id: str, paused: bool, *, expected_version: int | None = None
    ) -> dict[str, Any]:
        return self.update(watch_id, {"enabled": not paused, "expected_version": expected_version})

    # ---- MCP polling grants --------------------------------------------------------------------
    def mcp_tools(self) -> dict[str, Any]:
        tools = []
        for tool in self._mcp_tools():
            operation = self._mcp_sensor.operation(tool)
            feed = operation.contract.feed if operation else None
            tools.append(
                {
                    "key": tool.permission_key,
                    "name": tool.name,
                    "source": tool.source,
                    "server_identity": tool.server_identity,
                    "destination": tool.data_egress or tool.server_identity,
                    "input_schema": tool.spec.input_schema,
                    "read_only_hint": False,
                    "pollable": operation is not None,
                    "importance_fields": [
                        field
                        for field in ("sender", "priority", "label", "mentioned")
                        if feed and getattr(feed, "labels" if field == "label" else field)
                    ],
                    "account": operation.contract.account if operation is not None else "",
                    "reason": "" if operation else "Foreground only. No reviewed read scope.",
                    "minimum_interval_s": FLOORS["mcp"],
                    "battery_multiplier": BATTERY_STRETCH,
                }
            )
        return {"tools": tools}

    @staticmethod
    def _public_grant(grant: dict[str, Any]) -> dict[str, Any]:
        return {key: grant[key] for key in (
            "id", "watch_id", "server_identity", "tool_name", "destination", "arguments",
            "created_at",
        )}  # fmt: skip

    def mcp_grants(self) -> dict[str, Any]:
        self.reconcile_mcp_schemas()
        return {"grants": [self._public_grant(g) for g in self._store.list_read_grants()]}

    def grant_mcp_read(
        self, tool_name: str, arguments: dict[str, Any], watch_id: str | None = None
    ) -> dict[str, Any]:
        raise ValueError("Approve a reviewed MCP automation to grant its background read access.")

    def mcp_approval_preview(
        self,
        watch: dict[str, Any],
        level: str | None = None,
    ) -> dict[str, Any]:
        level = level if level is not None else watch["level"]
        try:
            tool, grant = self._mcp_sensor.grant_for({**watch, "level": level})
            operation = self._mcp_sensor.verified_operation(tool)
        except TargetRefused as exc:
            return {"available": False, "reason": self._mask(str(exc))}
        return {
            "available": True,
            "reason": "",
            "source": tool.source,
            "destination": self._mask(grant["destination"]),
            "account": operation.contract.account,
            "tool": tool.name,
            "arguments": grant["arguments"],
            "interval_s": watch["interval_s"],
            "level": level,
            "battery_multiplier": BATTERY_STRETCH,
            "binding": canonical_hash(watch, grant),
        }

    def approve_mcp_proposal(
        self,
        watch: dict[str, Any],
        level: str,
        review_token: str,
        mcp_binding: str | None,
    ) -> dict[str, Any]:
        if level not in ("notice", "suggest"):
            raise ValueError("A proposed MCP watch starts at Notice or Suggest.")
        with self._mcp_access_lock:
            preview = self.mcp_approval_preview(watch, level)
            if not preview["available"]:
                raise ValueError(preview["reason"])
            if mcp_binding is None or mcp_binding != preview["binding"]:
                raise ValueError("The MCP read scope changed. Review the automation again.")
            _, grant = self._mcp_sensor.grant_for({**watch, "level": level})
            if canonical_hash(watch, grant) != mcp_binding:
                raise ValueError("The MCP read scope changed. Review the automation again.")
            grant_id = uuid.uuid4().hex
            review = self._store.review(watch["id"])
            if review and review["replaces"]:
                original = self.get(review["replaces"])
                if original["kind"] != "mcp" or original["predicate"].get("routine"):
                    raise ValueError("Review the connected automation again.")
                row = self._store.update_watch(
                    original["id"],
                    consume_review=(watch["id"], review_token),
                    new_read_grant=(grant_id, grant),
                    name=watch["name"],
                    target=watch["target"],
                    predicate=watch["predicate"],
                    interval_s=watch["interval_s"],
                    instruction=watch["instruction"],
                    level=cast(WatchLevel, level),
                )
            else:
                row = self._store.activate_mcp_watch(
                    watch["id"], review_token, cast(WatchLevel, level), grant_id, grant
                )
            if row is None:
                raise ValueError("The MCP automation changed. Review it again.")
        self._audit_grant("mcp_read_grant_created", {**grant, "id": grant_id}, row["id"])
        if row["id"] != watch["id"]:
            self._emit_status(watch["id"], "deleted")
        self._emit_status(row["id"], row["status"])
        self._inbox_changed()
        return self.describe(row)

    def _audit_grant(self, event: str, grant: dict[str, Any], watch_id: str | None) -> None:
        self._audit.write(
            event,
            grant_id=grant["id"],
            watch_id=watch_id,
            server_identity=grant["server_identity"],
            tool=grant["tool_name"],
            destination=grant["destination"],
        )

    def _mcp_live(self, watch: dict[str, Any]) -> bool:
        if self._halted:
            return False
        current = self._store.get_watch(watch["id"])
        if (
            current is None
            or current["status"] != "active"
            or current["revision"] != watch["revision"]
        ):
            return False
        state = self._store.get_state(watch["id"]) or {}
        return (
            not state.get("paused_reason")
            and effective_level(
                current["level"],
                self._settings().proactivity_level,
            )
            != "off"
            and watch_scope(current) == watch_scope(watch)
        )

    def _revoke_grant(self, grant: dict[str, Any], event: str) -> bool:
        with self._mcp_access_lock:
            watch = self._store.get_watch(grant["watch_id"])
            affected = {watch["id"]: watch["revision"]} if watch is not None else {}
            paused = self._store.revoke_read_grant(grant["id"], affected)
        if paused is None:
            return False
        self._mcp_sensor.cancel(grant["id"])
        self._audit_grant(event, grant, grant["watch_id"])
        for watch_id in paused:
            self._emit_status(watch_id, "paused", "grant_revoked")
        return True

    def revoke_mcp_grant(self, grant_id: str) -> bool:
        grant = next((g for g in self._store.list_read_grants() if g["id"] == grant_id), None)
        return grant is not None and self._revoke_grant(grant, "mcp_read_grant_revoked")

    def _invalidate_mcp_grant(self, grant_id: str) -> None:
        grant = next((g for g in self._store.list_read_grants() if g["id"] == grant_id), None)
        if grant is not None:
            self._revoke_grant(grant, "mcp_read_grant_invalidated")

    def invalidate_mcp_grants(self, server_identity: str) -> None:
        for grant in self._store.list_read_grants():
            if grant["server_identity"] == server_identity:
                self._revoke_grant(grant, "mcp_read_grant_invalidated")

    def invalidate_mcp_tools(self, keys: set[str]) -> None:
        if not keys:
            return
        servers = {server.identity(): server.name for server in self._settings().mcp_servers}
        for grant in self._store.list_read_grants():
            remote = grant["tool_name"].split("/", 2)[-1]
            server = servers.get(grant["server_identity"], "")
            if grant["tool_name"] in keys or display_tool_name(server, remote) in keys:
                self._revoke_grant(grant, "mcp_read_grant_invalidated")

    def reconcile_mcp_schemas(self) -> None:
        grants = self._store.list_read_grants()
        if not grants:
            return
        tools = {(t.server_identity, t.permission_key or t.name): t for t in self._mcp_tools()}
        for grant in grants:
            current = tools.get((grant["server_identity"], grant["tool_name"]))
            if current is None and not self._mcp_catalog_known(grant["server_identity"]):
                continue
            operation = self._mcp_sensor.operation(current) if current is not None else None
            if (
                not operation
                or operation.credential_generation != grant["credential_generation"]
                or operation_scope(operation) != grant["schema_hash"]
            ):
                self._revoke_grant(grant, "mcp_read_grant_invalidated")

    def _invalidate_changed_watch_grants(self, watch: dict[str, Any]) -> None:
        for grant in self._store.list_read_grants():
            if grant["watch_id"] == watch["id"] and (
                watch["kind"] != "mcp" or grant["scope_hash"] != watch_scope(watch)
            ):
                self._revoke_grant(grant, "mcp_read_grant_invalidated")

    # ---- the dry run and its egress preview --------------------------------------------------
    def egress_preview(self, watch: dict[str, Any]) -> dict[str, Any] | None:
        raw = self._sensors[watch["kind"]].egress(watch["target"])
        if raw is None:
            return None
        text = json.dumps(raw, ensure_ascii=False, default=str)
        masked = json.loads(self._mask(text))
        return {**masked, "mentions_your_data": mentions(text, self._profile_values())}

    def test_watch(self, watch_id: str) -> dict[str, Any]:
        """Run one check now without storing anything, and show what would leave the computer."""
        watch = self.get(watch_id)
        if watch["status"] == "proposed":
            raise ValueError("Approve this proposed watch before running a live test.")
        sensor = self._sensors[watch["kind"]]
        egress = self.egress_preview(watch)
        try:
            sensor.validate(watch["target"], watch["predicate"])
        except TargetRefused as exc:
            return {"ok": False, "error": str(exc), "egress": egress}
        state = self._store.get_state(watch_id) or {}
        try:
            if isinstance(sensor, McpSensor):
                reading = sensor.check(
                    watch["target"],
                    watch["predicate"],
                    state.get("cursor"),
                    self._clock(),
                    watch=watch,
                )
            else:
                reading = sensor.check(
                    watch["target"], watch["predicate"], state.get("cursor"), self._clock()
                )
        except (SensorError, ToolFailed, OSError, ValueError) as exc:
            return {"ok": False, "error": self._mask(str(exc))[:300], "egress": egress}
        evidence = json.loads(self._mask(json.dumps(reading.evidence, default=str)))
        self._audit.write("watch_tested", watch_id=watch_id, matched=reading.changed)
        return {
            "ok": True,
            "baseline": state.get("cursor") is None,
            "matched": reading.changed,
            "title": self._mask(reading.title),
            "summary": self._mask(reading.summary),
            "evidence": clip_strings(evidence, 600),
            "egress": egress,
        }

    def page_watches(self) -> list[dict[str, Any]]:
        """Active page watches, for the egress summary."""
        out = []
        for watch in self._store.list_watches("active"):
            if watch["kind"] == "page":
                preview = self.egress_preview(watch) or {}
                out.append(
                    {"id": watch["id"], "name": watch["name"], "host": preview.get("destination")}
                )
        return out

    # ---- the inbox ---------------------------------------------------------------------------
    def public_item(self, row: dict[str, Any]) -> dict[str, Any]:
        item = {k: row.get(k) for k in (
            "id", "watch_id", "watch_revision", "urgency", "title", "summary", "evidence",
            "source_label", "suggested_action", "status", "snooze_until", "chat_id", "created_at",
        )}  # fmt: skip
        src = str(item.get("source_label") or "")
        item["read"] = item.get("status") != "unread"
        evidence = row.get("evidence", {})
        item["hud_title"] = item["title"]
        if evidence.get("outcome") in ("stopped midway", "ask_later") or evidence.get(
            "scheduled_analysis"
        ):
            item["task_result"] = True
            key, chat_id = evidence.get("undo_key"), item.get("chat_id")
            item["undo_key"] = (
                key if key and chat_id and self._undo_available(key, chat_id) else None
            )
        if evidence.get("scheduled_analysis"):
            item["analysis_pending"] = bool(evidence.get("analysis_pending"))
        if row.get("source_kind") == "mcp" or src.startswith("MCP "):
            item["source_kind"] = "mcp"
        elif src.startswith(("Page ", "Online ")):
            item["source_kind"] = "online"
        else:
            item["source_kind"] = "local"
        if item["source_kind"] == "mcp":
            item.pop("evidence", None)
            item.pop("summary", None)
            item.pop("suggested_action", None)
            entries = evidence.get("items")
            first = entries[0] if isinstance(entries, list) and entries else {}
            fields = [src]
            if isinstance(first, dict):
                for keys in (HUD_FIELDS[:2], HUD_FIELDS[2:]):
                    for key in keys:
                        value = first.get(key)
                        if isinstance(value, str) and value.strip():
                            fields.append(" ".join(value.split()))
                            break
            item["hud_subtitle"] = " · ".join(fields)[:120]
            item["match_reason"] = (
                evidence.get("match_reason") or "New items matched this automation."
            )
            item["count"] = evidence.get("count", 1)
            if evidence.get("invitation") is True:
                item["invitation"] = "New activity matches this automation. Want to take a look?"
        else:
            item["hud_subtitle"] = str(item["summary"] or "")[:140]
        approvals = (
            []
            if self._halted or self._settings().proactivity_level == "off"
            else (self._store.list_ask_later(_iso(self._clock()), item_id=row["id"]))
        )
        if approvals:
            item["ask_later"] = self._public_ask_later(approvals[0])
        return item

    @staticmethod
    def _public_ask_later(row: dict[str, Any]) -> dict[str, Any]:
        return {**{key: row[key] for key in (
            "id", "item_id", "watch_id", "watch_revision", "arguments", "preview", "risk",
            "reason", "expires_at", "status",
        )}, "tool": row["tool_name"]}  # fmt: skip

    def ask_later_list(self) -> dict[str, Any]:
        if self._halted or self._settings().proactivity_level == "off":
            return {"items": []}
        return {"items": [
            self._public_ask_later(row) for row in self._store.list_ask_later(_iso(self._clock()))
        ]}  # fmt: skip

    def ask_later_dismiss(self, ask_later_id: str) -> dict[str, Any]:
        dismissed = self._store.resolve_ask_later(ask_later_id, "dismissed", _iso(self._clock()))
        if dismissed:
            self._audit.write("ask_later_dismissed", ask_later_id=ask_later_id)
            self._inbox_changed()
        return {"dismissed": dismissed}

    def inbox(
        self, status: str | None = None, limit: int = 50, before: str | None = None
    ) -> dict[str, Any]:
        """One page of the inbox, newest first. ``before`` is the ``next_before`` of the page
        already shown. An item's ``wait_reason`` says why it did not interrupt."""
        if status not in (None, "unread", "read", "snoozed", "dismissed", "opened"):
            raise ValueError(f"unknown inbox status {status!r}")
        if before is not None and (not isinstance(before, str) or not before):
            raise ValueError("before must be a notice id")
        page = max(1, min(limit, 200))
        now = _iso(self._clock())
        items = self._store.list_inbox(status=status, limit=page, now=now, before=before)  # type: ignore[arg-type]
        proposals = [self.describe(w) for w in self._store.list_watches("proposed")]
        return {
            "items": [
                {**self.public_item(i), "wait_reason": i.get("wait_reason") or ""} for i in items
            ],
            "next_before": items[-1]["id"] if len(items) == page else None,
            "proposals": proposals,
            "unread_count": self._store.unread_count(),
        }

    def attention(self) -> dict[str, Any]:
        """Count reviews outside the unread badge, including read items awaiting approval."""
        parents = {a["item_id"] for a in self.ask_later_list()["items"]}
        pending = len(self._store.list_watches("proposed"))
        for item_id in parents:
            row = self._store.get_item(item_id)
            if row and row["status"] != "unread":
                pending += 1
        return {**self.summary(), "pending_actions": pending}

    def _inbox_changed(self) -> None:
        self._emit("inbox.changed", {"unread_count": self._store.unread_count()})

    def snooze(self, item_id: str, minutes: int) -> dict[str, Any]:
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 10080:
            raise ValueError("Snooze for 1 minute to 7 days.")
        item = self._store.get_item(item_id)
        if item and item["evidence"].get("analysis_pending"):
            raise ValueError("Wait for the local task to finish before snoozing its result.")
        until = _iso(self._clock() + timedelta(minutes=minutes))
        done = self._store.snooze(item_id, until)
        if done:
            self._inbox_changed()
        return {"snoozed": done, "until": until}

    def dismiss(self, item_id: str) -> dict[str, Any]:
        done = self._store.dismiss(item_id)
        if done:
            self._inbox_changed()
        return {"dismissed": done}

    def post_spa_event(self, kind: str, key: str, title: str, detail: str = "") -> None:
        self.spa_events.post(kind, key, title, detail)
