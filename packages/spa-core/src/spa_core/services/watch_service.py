"""Proactive watches (ADR-0060): one scheduler thread running Tier 1 checks.

- With ``proactivity_level == "off"`` (the default) the thread does not start.
- A check that finds nothing writes its progress and emits **no** event, so the companion's and
  the model's idle timers are never reset by a background poll.
- Only a real change can make an inbox item; ``NoticeGate`` decides whether it may interrupt.
  ``notice.created``, ``inbox.changed`` and ``watch.status`` are emitted only on real changes.
- On battery every interval is stretched 4x, page watches wait, and no digest is written.
- Targets are checked against secrets, SPA's own data and protected folders when a watch is made
  and again before every check.
- The kill switch (``pause_all``) stops every check until the user resumes watches.

Only the user creates, changes or deletes a watch: the service never rewrites a definition on
its own. A noisy or failing watch is held through ``watch_state.paused_reason`` instead.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from spa_core.config import Settings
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
from spa_core.shared.text import clip_strings
from spa_core.storage.audit import AuditLog
from spa_core.storage.watches import NewItem, WatchKind, WatchPatch, WatchStatePatch, WatchStore
from spa_core.tools.base import Tool, ToolFailed

LEVELS = ("off", "notice", "suggest", "act")
KINDS = ("time", "folder", "page", "mcp", "spa")
# The shortest interval per kind, in seconds; page watches respect site terms and rate limits.
FLOORS = {"time": 30, "folder": 60, "page": 900, "mcp": 300, "spa": 30}
DEFAULT_INTERVALS = {"time": 60, "folder": 300, "page": 3600, "mcp": 900, "spa": 60}
MAX_INTERVAL_S = 7 * 24 * 3600
BATTERY_STRETCH = 4
MAX_ERRORS = 5
MAX_WATCHES = 50
TICK_S = 15.0
KILL_SWITCH = "kill_switch"

Emit = Callable[[str, dict[str, Any]], None]


def effective_level(watch_level: str, global_level: str) -> str:
    """A watch's level, never above the global one."""
    a = LEVELS.index(watch_level) if watch_level in LEVELS else 0
    b = LEVELS.index(global_level) if global_level in LEVELS else 0
    return LEVELS[min(a, b)]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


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
        emit: Emit,
        audit: AuditLog,
        agent_busy: Callable[[], bool] = lambda: False,
        find_tool: Callable[[str], Tool | None] = lambda name: None,
        mask: Callable[[str], str] = lambda text: text,
        profile_values: Callable[[], tuple[str, ...]] = tuple,
        power: Callable[[], PowerStatus] = power_status,
        focus: Callable[[], FocusState] = user_focus_busy,
        digest: Callable[[dict[str, Any]], str | None] | None = None,
        on_item: Callable[[dict[str, Any], dict[str, Any]], object] | None = None,
        sensors: dict[str, Sensor] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        tick_s: float = TICK_S,
    ) -> None:
        """``digest`` writes a warm, zero-tool summary of a change (``agent.proactive``) or
        returns None; ``on_item`` runs an Act-level watch's approved routine."""
        self._store = store
        self._settings = settings
        self._emit = emit
        self._audit = audit
        self._agent_busy = agent_busy
        self._mask = mask
        self._profile_values = profile_values
        self._power = power
        self._digest = digest
        self._on_item = on_item
        self._clock = clock
        self._tick_s = max(0.05, tick_s)
        self.spa_events = SpaEvents()
        self._sensors: dict[str, Sensor] = {
            "folder": FolderSensor(lambda: list(self._settings().allowed_folders)),
            "page": PageSensor(),
            "time": ScheduleSensor(),
            "mcp": McpSensor(find_tool, lambda: dict(self._settings().risk_overrides)),
            "spa": SpaSensor(self.spa_events),
            **(sensors or {}),
        }
        self.gate = NoticeGate(
            focus_busy=lambda: _focus_reason(focus()),
            agent_busy=agent_busy,
        )
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()  # one check at a time: the thread or a test
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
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
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, daemon=True, name="spa-watches")
                self._thread.start()
        return True

    def stop(self, timeout_s: float = 5.0) -> None:
        with self._lock:
            worker, self._thread = self._thread, None
            self._stop.set()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout_s)

    def reconcile(self) -> None:
        """Follow the global level after a settings change: off stops the thread."""
        if self._settings().proactivity_level == "off":
            self.stop()
        else:
            self.start()

    def _loop(self) -> None:
        while not self._stop.wait(self._tick_s):
            try:
                self.tick()
            except Exception as exc:  # a bad watch must not end the scheduler
                self._audit.write("watch_tick_failed", error=type(exc).__name__)

    def tick(self, now: datetime | None = None) -> int:
        """Check every due watch once. Returns how many were checked."""
        s = self._settings()
        if self._halted or s.proactivity_level == "off":
            return 0
        now = now or self._clock()
        power = self._power()
        checked = 0
        with self._poll_lock:
            for watch in self._store.list_watches("active"):
                if self._halted or self._settings().proactivity_level == "off":
                    break
                if effective_level(watch["level"], s.proactivity_level) == "off":
                    continue
                state = self._store.get_state(watch["id"]) or {}
                if state.get("paused_reason"):
                    continue
                if watch["kind"] == "page" and power.on_battery:
                    continue  # page watches wait for the charger (ADR-0058)
                if not _due(state.get("next_check_at"), now):
                    continue
                self._check(watch, state, now, power, s)
                checked += 1
        return checked

    def _interval(self, watch: dict[str, Any], power: PowerStatus) -> int:
        seconds = max(int(watch["interval_s"]), FLOORS.get(watch["kind"], 60))
        return seconds * (BATTERY_STRETCH if power.on_battery else 1)

    def _check(
        self,
        watch: dict[str, Any],
        state: dict[str, Any],
        now: datetime,
        power: PowerStatus,
        s: Settings,
    ) -> None:
        watch_id = watch["id"]
        sensor = self._sensors[watch["kind"]]
        stamps: WatchStatePatch = {
            "last_checked_at": _iso(now),
            "next_check_at": _iso(now + timedelta(seconds=self._interval(watch, power))),
        }
        try:
            sensor.validate(watch["target"], watch["predicate"])
        except TargetRefused as exc:
            self._hold(watch_id, "target_not_allowed", str(exc))
            return
        try:
            reading = sensor.check(watch["target"], watch["predicate"], state.get("cursor"), now)
        except (SensorError, ToolFailed, OSError, ValueError) as exc:
            errors = int(state.get("error_count") or 0) + 1
            self._store.update_state(watch_id, **{**stamps, "error_count": errors})
            if errors >= MAX_ERRORS:
                self._hold(watch_id, "errors", self._mask(str(exc))[:200])
            return
        progress: WatchStatePatch = {**stamps, "cursor": reading.cursor, "error_count": 0}
        if not reading.changed:
            self._store.update_state(watch_id, **{**progress, "consecutive_matches": 0})
            return  # nothing changed: no event, no model, no lease
        verdict = self.gate.decide(
            state,
            reading.fingerprint,
            now=now,
            quiet=(s.quiet_hours_enabled, s.quiet_hours_start, s.quiet_hours_end),
            may_flap=watch["kind"] != "time",
        )
        if verdict.action == "drop":
            self._store.update_state(watch_id, **progress)
            return
        level = effective_level(watch["level"], s.proactivity_level)
        item: NewItem = {
            "fingerprint": reading.fingerprint,
            "title": reading.title[:200],
            "summary": self._summary(reading, power)[:600],
            "source_label": reading.source_label[:80],
            "evidence": clip_strings(reading.evidence, 600),
            "urgency": "normal",
            "suggested_action": watch["instruction"] if level in ("suggest", "act") else "",
        }
        patch: WatchStatePatch = {
            **progress,
            "last_matched_at": _iso(now),
            "consecutive_matches": int(state.get("consecutive_matches") or 0) + 1,
        }
        if verdict.action == "interrupt":
            patch["last_notified_at"] = _iso(now)
        if verdict.pause_reason:
            patch["paused_reason"] = verdict.pause_reason
        row = self._store.commit_check(watch_id, watch["revision"], state=patch, item=item)
        if row is None:
            return  # the watch changed meanwhile, or this change was already in the inbox
        self.gate.delivered(verdict, now)
        unread = self._store.unread_count()
        interrupt = verdict.action == "interrupt"
        self._audit.write(
            "watch_notice", watch_id=watch_id, item_id=row["id"], interrupt=interrupt,
            reasons=list(verdict.reasons),
        )  # fmt: skip
        self._emit(
            "notice.created",
            {"item": self.public_item(row), "interrupt": interrupt, "unread_count": unread},
        )
        self._emit("inbox.changed", {"unread_count": unread})
        if verdict.pause_reason:
            self._emit_status(watch_id, "paused", verdict.pause_reason)
        if level == "act" and self._on_item is not None:
            try:
                self._on_item(watch, row)
            except (OSError, RuntimeError, ValueError) as exc:
                self._audit.write("watch_act_failed", watch_id=watch_id, error=str(exc)[:200])

    def _summary(self, reading: Reading, power: PowerStatus) -> str:
        """The Tier 1 digest when the model is warm and on the charger, else the plain one."""
        if self._digest is not None and not power.on_battery:
            try:
                written = self._digest(reading.evidence)
            except (OSError, RuntimeError, ValueError):
                written = None
            if written:
                return written
        return reading.summary

    def _hold(self, watch_id: str, reason: str, detail: str = "") -> None:
        self._store.update_state(watch_id, paused_reason=reason)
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
        self._halted = True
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
        emitted = False
        for watch in active:
            state = self._store.get_state(watch["id"]) or {}
            if not state.get("paused_reason"):
                self._emit_status(watch["id"], "active")
                emitted = True
        if not emitted:
            self._emit("watch.status", {"paused": False})

    # ---- what the user does ------------------------------------------------------------------
    def _validated(self, kind: Any, target: Any, predicate: Any) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown watch kind {kind!r}")
        if not isinstance(target, dict) or not isinstance(predicate, dict):
            raise ValueError("target and predicate must be objects")
        try:
            json.dumps([target, predicate], allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("target and predicate must be plain JSON") from exc
        try:
            self._sensors[kind].validate(target, predicate)
        except TargetRefused as exc:
            raise ValueError(str(exc)) from exc

    @staticmethod
    def _interval_of(kind: str, value: Any) -> int:
        if value is None:
            return DEFAULT_INTERVALS[kind]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError("interval_s must be a positive number of seconds")
        return max(FLOORS[kind], min(value, MAX_INTERVAL_S))

    def describe(self, watch: dict[str, Any]) -> dict[str, Any]:
        state = self._store.get_state(watch["id"]) or {}
        paused_reason = state.get("paused_reason")
        if self._halted and watch["status"] == "active":
            paused_reason = KILL_SWITCH
        return {
            **watch,
            "enabled": watch["status"] == "active",
            "proposed": watch["status"] == "proposed",
            "effective_level": effective_level(watch["level"], self._settings().proactivity_level),
            "paused_reason": paused_reason,
            "last_checked_at": state.get("last_checked_at"),
            "next_check_at": state.get("next_check_at"),
            "last_matched_at": state.get("last_matched_at"),
            "error_count": state.get("error_count", 0),
            "consecutive_dismissals": state.get("consecutive_dismissals", 0),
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

    def create(self, params: dict[str, Any], *, status: str = "active") -> dict[str, Any]:
        if len(self._store.list_watches()) >= MAX_WATCHES:
            raise ValueError(f"SPA keeps at most {MAX_WATCHES} watches.")
        kind = params.get("kind")
        raw_target = params.get("target", {})
        if isinstance(raw_target, str):
            key_for = {"folder": "path", "page": "url", "time": "at", "mcp": "tool", "spa": "event"}
            target = {key_for.get(str(kind), "value"): raw_target.strip()}
        else:
            target = raw_target
        predicate = params.get("predicate", {})
        self._validated(kind, target, predicate)
        name = str(params.get("name") or "").strip()[:80] or f"{kind} watch"
        level = params.get("level", "notice")
        if level not in LEVELS:
            raise ValueError(f"unknown level {level!r}")
        if level == "act":
            raise ValueError("A watch reaches Act only after its routine's rehearsal is approved.")
        watch = self._store.create_watch(
            name=name,
            kind=cast(WatchKind, kind),
            target=target,
            predicate=predicate,
            interval_s=self._interval_of(str(kind), params.get("interval_s")),
            level=level,
            status=status,  # type: ignore[arg-type]
            instruction=str(params.get("instruction") or "")[:1000],
        )
        self._audit.write("watch_created", watch_id=watch["id"], watch_kind=kind, status=status)
        self._emit_status(watch["id"], status)
        return self.describe(watch)

    def update(self, watch_id: str, params: dict[str, Any]) -> dict[str, Any]:
        current = self.get(watch_id)
        changes: WatchPatch = {}
        if "name" in params:
            changes["name"] = str(params["name"]).strip()[:80] or current["name"]
        kind = params.get("kind", current["kind"])
        target = params.get("target", current["target"])
        predicate = params.get("predicate", current["predicate"])
        if {"kind", "target", "predicate"} & params.keys():
            self._validated(kind, target, predicate)
            changes.update(kind=kind, target=target, predicate=predicate)
        if "interval_s" in params:
            changes["interval_s"] = self._interval_of(str(kind), params["interval_s"])
        if "level" in params:
            if params["level"] not in LEVELS:
                raise ValueError(f"unknown level {params['level']!r}")
            if params["level"] == "act" and current["level"] != "act":
                raise ValueError("Use the rehearsal to approve Act for a watch.")
            changes["level"] = params["level"]
        if "instruction" in params:
            changes["instruction"] = str(params["instruction"] or "")[:1000]
        enabled = params.get("enabled") if isinstance(params.get("enabled"), bool) else None
        routine_changed = bool({"kind", "target", "predicate", "instruction"} & changes.keys())
        if routine_changed and current["level"] == "act" and changes.get("level", "act") == "act":
            changes["level"] = "suggest"  # a changed routine needs a new rehearsal (ADR-0061)
        revision = params.get("revision")
        if changes or enabled is None:
            updated = self._store.update_watch(
                watch_id,
                expected_revision=revision if isinstance(revision, int) else None,
                **changes,
            )
            if updated is None:
                raise ValueError("The watch changed or was removed. Reload and try again.")
            self._audit.write("watch_updated", watch_id=watch_id, fields=sorted(changes))
        else:
            updated = current
        if enabled is not None:
            return self.set_paused(watch_id, not enabled)
        return self.describe(updated)

    def approve_act(self, watch_id: str, revision: int) -> dict[str, Any]:
        """Raise a watch to Act after the user approved its rehearsal at ``revision``."""
        updated = self._store.update_watch(
            watch_id, expected_revision=revision, level="act", status="active"
        )
        if updated is None:
            raise ValueError("The watch changed since the rehearsal. Rehearse it again.")
        self._audit.write("watch_act_approved", watch_id=watch_id)
        self._emit_status(watch_id, "active")
        return self.describe(updated)

    def approve_proposal(self, watch_id: str, level: str = "notice") -> dict[str, Any]:
        watch = self.get(watch_id)
        if watch["status"] != "proposed":
            raise ValueError("That watch is not waiting for approval.")
        if level not in ("notice", "suggest"):
            raise ValueError("A proposed watch starts at Notice or Suggest.")
        updated = self._store.update_watch(
            watch_id, expected_revision=watch["revision"], status="active", level=level
        )
        if updated is None:
            raise ValueError("The watch changed. Reload and try again.")
        self._audit.write("watch_proposal_approved", watch_id=watch_id, level=level)
        self._emit_status(watch_id, "active")
        return self.describe(updated)

    def delete(self, watch_id: str) -> dict[str, Any]:
        deleted = self._store.delete_watch(watch_id)
        if deleted:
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

    def set_paused(self, watch_id: str, paused: bool) -> dict[str, Any]:
        watch = self.get(watch_id)
        state = self._store.get_state(watch_id) or {}
        if paused:
            if watch["status"] != "paused":
                watch = self._store.update_watch(watch_id, status="paused") or watch
                self._emit_status(watch_id, "paused", "user")
        else:
            if watch["status"] == "proposed":
                raise ValueError("Approve the proposed watch first.")
            if watch["status"] != "active":
                watch = self._store.update_watch(watch_id, status="active") or watch
                self._emit_status(watch_id, "active")
            elif state.get("paused_reason"):
                self._store.update_state(
                    watch_id, paused_reason=None, consecutive_matches=0, error_count=0
                )
                self._emit_status(watch_id, "active")
        self._audit.write("watch_paused" if paused else "watch_resumed", watch_id=watch_id)
        return self.describe(watch)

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
        sensor = self._sensors[watch["kind"]]
        egress = self.egress_preview(watch)
        try:
            sensor.validate(watch["target"], watch["predicate"])
        except TargetRefused as exc:
            return {"ok": False, "error": str(exc), "egress": egress}
        state = self._store.get_state(watch_id) or {}
        try:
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
    @staticmethod
    def public_item(row: dict[str, Any]) -> dict[str, Any]:
        item = {k: row.get(k) for k in (
            "id", "watch_id", "watch_revision", "urgency", "title", "summary", "evidence",
            "source_label", "suggested_action", "status", "snooze_until", "chat_id", "created_at",
        )}  # fmt: skip
        src = str(item.get("source_label") or "")
        item["read"] = item.get("status") != "unread"
        if src.startswith(("Page ", "Online ")):
            item["source_kind"] = "online"
        elif src.startswith("MCP "):
            item["source_kind"] = "mcp"
        else:
            item["source_kind"] = "local"
        return item

    def inbox(self, status: str | None = None, limit: int = 50) -> dict[str, Any]:
        if status not in (None, "unread", "read", "snoozed", "dismissed", "opened"):
            raise ValueError(f"unknown inbox status {status!r}")
        items = self._store.list_inbox(status=status, limit=max(1, min(limit, 200)))  # type: ignore[arg-type]
        proposals = [self.describe(w) for w in self._store.list_watches("proposed")]
        return {
            "items": [self.public_item(i) for i in items],
            "proposals": proposals,
            "unread_count": self._store.unread_count(),
        }

    def _inbox_changed(self) -> None:
        self._emit("inbox.changed", {"unread_count": self._store.unread_count()})

    def snooze(self, item_id: str, minutes: int) -> dict[str, Any]:
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 10080:
            raise ValueError("Snooze for 1 minute to 7 days.")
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
