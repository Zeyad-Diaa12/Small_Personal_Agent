"""When reminders ring and how notices reach the user (ADR-0065, plan step 2). Offline."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.config import Settings
from spa_core.integrations.win32_system import FocusState, PowerStatus
from spa_core.services.sensors import NoticeGate, Reading, ScheduleSensor, TargetRefused
from spa_core.services.sensors.base import fingerprint
from spa_core.services.sensors.schedule_sensor import describe_schedule
from spa_core.services.watch_service import WatchService
from spa_core.storage.audit import AuditLog
from spa_core.storage.watches import WatchStore

NOW = datetime(2026, 12, 14, 10, 0, 59, tzinfo=UTC)  # a Monday
MINUTE = timedelta(minutes=1)


class Feed:
    """A source that finds something new on every check after its first."""

    def __init__(self) -> None:
        self.checks = 0

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None: ...

    def egress(self, target: dict[str, Any]) -> None:
        return None

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        self.checks += 1
        return Reading(
            changed=cursor is not None, cursor=self.checks, title="New file",
            fingerprint=fingerprint("feed", str(self.checks)),
        )  # fmt: skip


class Spa:
    """One SPA over a watches.db: ``Spa(path)`` again is SPA after a restart."""

    def __init__(self, path: Path, **kw: Any) -> None:
        self.now = NOW
        self.battery = False
        self.focus = FocusState()
        self.busy = False
        self.settings = Settings(allowed_folders=[str(path)], proactivity_level="suggest")
        self.settings.quiet_hours_enabled = False
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.store = WatchStore(path / "watches.db")
        self.service = WatchService(
            self.store, settings=lambda: self.settings, audit=AuditLog(path / "audit.jsonl"),
            emit=lambda m, p: self.events.append((m, p)), agent_busy=lambda: self.busy,
            power=lambda: PowerStatus(on_battery=self.battery), focus=lambda: self.focus,
            clock=lambda: self.now, **{"sensors": {"folder": Feed(), "spa": Feed()}, **kw},
        )  # fmt: skip

    def remind(self, name: str = "Water", **extra: Any) -> dict[str, Any]:
        target = extra.pop("target", {"every_minutes": 1})
        return self.service.create({"name": name, "kind": "time", "target": target, **extra})

    def feed(self, name: str = "Files", **extra: Any) -> dict[str, Any]:
        extra = {"level": "suggest", "target": {"path": "C:/x"}, "interval_s": 60, **extra}
        return self.service.create({"name": name, "kind": "folder", **extra})

    def tick(self, **later: float) -> int:
        self.now += timedelta(**later)
        return self.service.tick(self.now)

    @property
    def notices(self) -> list[dict[str, Any]]:
        return [p for m, p in self.events if m == "notice.created"]

    @property
    def rings(self) -> list[dict[str, Any]]:
        return [p["item"] for p in self.notices if p["interrupt"]]

    def close(self) -> None:
        self.service.stop()
        self.store.close()


@pytest.fixture
def start(tmp_path: Path) -> Any:
    running: list[Spa] = []

    def make(**kw: Any) -> Spa:
        running.append(Spa(tmp_path, **kw))
        return running[-1]

    yield make
    for spa in running:
        spa.close()


def _wait(condition: Any, seconds: float = 5) -> bool:
    done = threading.Event()
    for _ in range(int(seconds * 100)):
        if condition():
            return True
        done.wait(0.01)
    return False


# ---- exact times -----------------------------------------------------------------------------
@pytest.mark.parametrize("battery", [False, True])
def test_a_repeat_counts_a_full_interval_from_its_approval(start: Any, battery: bool) -> None:
    spa = start()
    spa.battery = battery
    proposed = spa.service.create(
        {"name": "Stretch", "kind": "time", "target": {"every_minutes": 1}}, status="proposed"
    )
    spa.now += timedelta(hours=3)  # it waited in the inbox
    approved = spa.service.approve_proposal(proposed["id"])
    first = spa.now + MINUTE
    assert approved["next_due_at"] == first.isoformat()
    assert approved["next_occurrences"][1] == (first + MINUTE).isoformat()
    for _ in range(3):  # the first check comes late and does not move the ring
        spa.tick(seconds=15)
    spa.tick(seconds=14)
    assert spa.notices == []  # never early
    spa.tick(seconds=1)
    assert len(spa.rings) == 1
    for _ in range(8):
        spa.tick(seconds=15)
    assert len(spa.rings) == 3  # 60 seconds apart, also on battery


def test_a_delay_counts_from_approval_and_a_passed_moment_is_refused(start: Any) -> None:
    spa = start()
    delay = spa.service.create(
        {"name": "Call", "kind": "time", "target": {"in_minutes": 10}}, status="proposed"
    )
    assert delay["schedule"] == "Once, 10 minutes after you approve it."
    moment = spa.service.create(
        {"name": "Bus", "kind": "time", "target": {"at": (NOW + 10 * MINUTE).isoformat()}},
        status="proposed",
    )
    spa.now += 30 * MINUTE
    approved = spa.service.approve_proposal(delay["id"])
    assert approved["next_due_at"] == (spa.now + 10 * MINUTE).isoformat()
    with pytest.raises(ValueError, match="has passed"):
        spa.service.approve_proposal(moment["id"])
    assert spa.store.get_watch(moment["id"])["status"] == "proposed"
    with pytest.raises(ValueError, match="has passed"):
        spa.remind(target={"at": NOW.isoformat()})


def test_resume_counts_again_and_refuses_a_moment_that_passed(start: Any) -> None:
    spa = start()
    repeat = spa.remind(target={"every_minutes": 10})
    once = spa.remind("Bus", target={"in_minutes": 5})
    for watch in (repeat, once):
        assert spa.service.set_paused(watch["id"], True)["next_due_at"] is None
    assert spa.tick(minutes=9) == 0
    resumed = spa.service.set_paused(repeat["id"], False)
    assert resumed["next_due_at"] == (spa.now + 10 * MINUTE).isoformat()
    with pytest.raises(ValueError, match="has passed"):
        spa.service.set_paused(once["id"], False)


def test_rings_missed_while_asleep_become_one_and_keep_their_rhythm(start: Any) -> None:
    spa = start()
    spa.remind(target={"every_minutes": 10})
    spa.tick(hours=8, minutes=3)
    (ring,) = spa.rings
    assert "This was due at" in ring["summary"]
    assert "47 earlier rings were missed." in ring["summary"]
    assert spa.tick(minutes=6) == 0
    assert spa.tick(minutes=1) == 1 and len(spa.rings) == 2


def test_a_restart_keeps_the_next_ring(start: Any) -> None:
    spa = start()
    watch = spa.remind(target={"every_minutes": 10})
    again = start()
    again.now = NOW + 4 * MINUTE
    due = again.service.describe(again.service.get(watch["id"]))["next_due_at"]
    assert due == (NOW + 10 * MINUTE).isoformat()


def test_an_older_repeat_cursor_still_rings_on_its_old_grid() -> None:
    sensor, target = ScheduleSensor(), {"every_s": 600}
    slot = int(NOW.timestamp()) // 600
    due = datetime.fromtimestamp((slot + 1) * 600, UTC)
    assert sensor.upcoming(target, slot, NOW) == [due]
    assert not sensor.check(target, {}, slot, due - timedelta(seconds=1)).changed
    assert sensor.check(target, {}, slot, due).changed


def test_a_clock_set_back_does_not_silence_a_repeat(start: Any) -> None:
    spa = start()
    spa.remind(target={"every_minutes": 5})
    spa.now -= timedelta(hours=2)
    spa.tick()
    for _ in range(5):
        spa.tick(minutes=1)
    assert len(spa.rings) == 1


# ---- the local calendar ----------------------------------------------------------------------
class Zone(tzinfo):
    """UTC+1 with summer time (+2) from 2026-03-29 02:00 to 2026-10-25 03:00, like much of
    Europe. Windows has no time zone database for ``zoneinfo``."""

    def _summer(self, wall: datetime) -> bool:
        start, end = datetime(2026, 3, 29, 2), datetime(2026, 10, 25, 3)
        wall = wall.replace(tzinfo=None, fold=wall.fold)
        if start <= wall.replace(fold=0) < start + timedelta(hours=1):
            return wall.fold == 1
        if end - timedelta(hours=1) <= wall.replace(fold=0) < end:
            return wall.fold == 0
        return start <= wall.replace(fold=0) < end

    def utcoffset(self, dt: datetime | None) -> timedelta:
        assert dt is not None
        return timedelta(hours=2 if self._summer(dt) else 1)

    def dst(self, dt: datetime | None) -> timedelta:
        return self.utcoffset(dt) - timedelta(hours=1)

    def tzname(self, dt: datetime | None) -> str:
        return "Test"

    def fromutc(self, dt: datetime) -> datetime:
        utc = dt.replace(tzinfo=None)
        summer = datetime(2026, 3, 29, 1) <= utc < datetime(2026, 10, 25, 1)
        repeated = datetime(2026, 10, 25, 1) <= utc < datetime(2026, 10, 25, 2)
        local = utc + timedelta(hours=2 if summer else 1)
        return local.replace(tzinfo=self, fold=int(repeated))


def _rings(
    sensor: ScheduleSensor, target: dict[str, Any], since: datetime, hours: int
) -> list[str]:
    """Every ring, in UTC, checking once a minute from activation."""
    _, cursor = sensor.activate(target, since)
    rings = []
    for minute in range(hours * 60):
        now = since + minute * MINUTE
        reading = sensor.check(target, {}, cursor, now)
        cursor = reading.cursor
        if reading.changed:
            rings.append(now.strftime("%d %H:%M"))
    return rings


def test_a_skipped_hour_rings_at_its_end_and_a_repeated_hour_rings_once() -> None:
    sensor = ScheduleSensor(tz=Zone)
    target = {"at": "02:30"}
    spring = _rings(sensor, target, datetime(2026, 3, 28, 12, tzinfo=UTC), 48)
    assert spring == ["29 01:00", "30 00:30"]  # 03:00 local, the first minute that exists
    autumn = _rings(sensor, target, datetime(2026, 10, 24, 12, tzinfo=UTC), 48)
    assert autumn == ["25 00:30", "26 01:30"]
    gap = ScheduleSensor.one_shot_at({"at": "2026-03-29T02:30"}, Zone())
    assert gap == datetime(2026, 3, 29, 1, tzinfo=UTC)


def test_a_daily_time_follows_a_changed_time_zone() -> None:
    zone: list[tzinfo] = [UTC]
    sensor = ScheduleSensor(tz=lambda: zone[0])
    _, cursor = sensor.activate({"at": "09:00"}, datetime(2026, 7, 1, 7, 30, tzinfo=UTC))
    zone[0] = Zone()  # two hours ahead: 09:00 there is 07:00 UTC, already past today
    late = sensor.check({"at": "09:00"}, {}, cursor, datetime(2026, 7, 1, 7, 31, tzinfo=UTC))
    assert late.changed and "09:00" in late.summary
    again = sensor.check({"at": "09:00"}, {}, late.cursor, datetime(2026, 7, 1, 9, 5, tzinfo=UTC))
    assert not again.changed
    zone[0] = UTC  # and back: the same day does not ring twice
    back = sensor.check({"at": "09:00"}, {}, late.cursor, datetime(2026, 7, 1, 9, 5, tzinfo=UTC))
    assert not back.changed


def test_a_daily_time_slept_through_rings_once_on_waking() -> None:
    sensor, target = ScheduleSensor(tz=lambda: UTC), {"at": "23:30"}
    _, cursor = sensor.activate(target, datetime(2026, 12, 14, 20, tzinfo=UTC))
    woke = datetime(2026, 12, 17, 8, tzinfo=UTC)
    reading = sensor.check(target, {}, cursor, woke)
    assert reading.changed and "2026-12-16 at 23:30" in reading.summary
    assert not sensor.check(target, {}, reading.cursor, woke + MINUTE).changed


def test_chosen_weekdays() -> None:
    sensor = ScheduleSensor(tz=lambda: UTC)
    target = {"at": "09:00", "days": ["mon", "tue", "wed", "thu", "fri"]}
    sensor.validate(target, {})
    assert describe_schedule(target) == "Every weekday at 09:00."
    assert describe_schedule({"at": "09:00", "days": ["fri", "mon"]}) == (
        "Every Monday and Friday at 09:00."
    )
    _, cursor = sensor.activate(target, NOW)  # Monday, after 09:00
    due = sensor.upcoming(target, cursor, NOW, 3)
    assert [d.day for d in due] == [15, 16, 17]
    friday = datetime(2026, 12, 18, 9, 1, tzinfo=UTC)
    assert [d.day for d in sensor.upcoming(target, "2026-12-18", friday)] == [21]
    weekly = {"at": "09:00", "days": ["sun"]}
    assert [d.day for d in sensor.upcoming(weekly, "2026-12-13", NOW, 2)] == [20, 27]
    for wrong in ([], ["mon", "mon"], ["monday"], "mon"):
        with pytest.raises(TargetRefused):
            sensor.validate({"at": "09:00", "days": wrong}, {})
    with pytest.raises(TargetRefused):
        sensor.validate({"every_s": 60, "days": ["mon"]}, {})


# ---- what may interrupt ----------------------------------------------------------------------
def test_inbox_only_is_silent_and_raising_the_level_replays_nothing(start: Any) -> None:
    spa = start()
    spa.remind(level="notice", predicate={"urgent": True})
    spa.remind("Tea", target={"every_minutes": 2})
    spa.settings.proactivity_level = "notice"  # the ceiling silences the other one
    spa.tick(minutes=2)
    assert len(spa.notices) == 2 and spa.rings == []
    spa.settings.proactivity_level = "suggest"
    spa.tick(seconds=10)
    assert spa.rings == []


def test_a_waiting_reminder_rings_once_when_free_and_says_why_it_waited(start: Any) -> None:
    spa = start()
    spa.remind()
    spa.focus = FocusState(True, "fullscreen")
    for _ in range(60):  # a burst: every minute for an hour
        spa.tick(minutes=1)
    assert len(spa.notices) == 60 and spa.rings == []
    page = spa.service.inbox(limit=50)
    assert len(page["items"]) == 50 and page["items"][0]["wait_reason"] == "fullscreen"
    rest = spa.service.inbox(limit=50, before=page["next_before"])
    assert len(rest["items"]) == 10 and rest["next_before"] is None
    assert len({i["id"] for i in page["items"] + rest["items"]}) == 60
    spa.focus, spa.busy = FocusState(), True
    spa.tick(seconds=10)
    assert spa.rings == []  # SPA is working
    spa.busy = False
    spa.tick(seconds=10)
    assert [r["id"] for r in spa.rings] == [page["items"][0]["id"]]  # only the newest rings
    spa.tick(seconds=10)
    assert len(spa.rings) == 1 and spa.store.unread_count() == 60


def test_quiet_hours_end_with_one_ring_for_all_and_urgent_passes(start: Any) -> None:
    spa = start()
    local = NOW.astimezone()
    spa.settings.quiet_hours_enabled = True
    spa.settings.quiet_hours_start = (local - timedelta(hours=1)).strftime("%H:%M")
    spa.settings.quiet_hours_end = (local + timedelta(hours=1)).strftime("%H:%M")
    for name in ("Water", "Tea", "Walk"):
        spa.remind(name, target={"in_minutes": 5})
    spa.remind("Pills", target={"in_minutes": 5}, predicate={"urgent": True})
    spa.tick(minutes=5)
    assert [r["title"] for r in spa.rings] == ["Pills"]
    spa.tick(hours=1)
    assert len(spa.rings) == 2 and len(spa.notices) == 5
    together = spa.rings[-1]
    assert together["bundled_count"] == 3 and len(together["item_ids"]) == 3
    assert set(together["summary"].split(" · ")) == {"Water", "Tea", "Walk"}


@pytest.mark.parametrize("change", ["pause", "hold", "edit", "delete", "off", "dismiss"])
def test_an_outdated_occurrence_does_not_ring_later(start: Any, change: str) -> None:
    spa = start()
    watch = spa.remind(target={"every_minutes": 5})
    spa.focus = FocusState(True, "busy")
    spa.tick(minutes=5)
    (item,) = spa.store.list_inbox()
    if change == "pause":
        spa.service.set_paused(watch["id"], True)
        spa.service.set_paused(watch["id"], False)
    elif change == "hold":
        spa.store.update_state(watch["id"], paused_reason="target_not_allowed")
    elif change == "edit":
        spa.service.update(watch["id"], {"target": {"every_minutes": 50}})
    elif change == "delete":
        spa.service.delete(watch["id"])
    elif change == "off":
        spa.settings.proactivity_level = "off"
        spa.service.reconcile()
        spa.settings.proactivity_level = "suggest"
    else:
        spa.service.dismiss(item["id"])
    spa.focus = FocusState()
    spa.tick(seconds=10)
    assert spa.rings == []


def test_a_finished_one_time_reminder_still_rings_once_after_a_restart(start: Any) -> None:
    spa = start()
    spa.remind(target={"in_minutes": 1})
    spa.focus = FocusState(True, "fullscreen")
    spa.tick(minutes=1)
    assert spa.rings == []
    again = start()
    again.now = spa.now + 5 * MINUTE
    again.tick()
    again.tick(seconds=20)
    assert len(again.rings) == 1


def test_stop_keeps_a_due_reminder_and_off_does_not_replay_repeats(start: Any) -> None:
    spa = start()
    spa.remind(target={"every_minutes": 10})
    spa.service.pause_all()
    spa.tick(minutes=11)
    assert spa.notices == []
    spa.service.resume_all()
    spa.tick()
    assert len(spa.rings) == 1  # a short Stop must not swallow a reminder
    spa.settings.proactivity_level = "off"
    spa.service.reconcile()
    spa.now += timedelta(hours=5)
    spa.settings.proactivity_level = "suggest"
    spa.service.reconcile()
    spa.tick(seconds=1)
    assert len(spa.rings) == 1
    spa.tick(minutes=10)
    assert len(spa.rings) == 2


def test_the_gate_keeps_an_inbox_only_reminder_silent() -> None:
    quiet = NoticeGate().decide({}, "a", now=NOW, inbox_only=True, is_reminder=True, urgent=True)
    assert (quiet.action, quiet.reasons) == ("inbox", ("notice",))


# ---- snoozes ---------------------------------------------------------------------------------
def test_a_snooze_ends_on_time_without_opening_the_inbox(start: Any) -> None:
    spa = start()
    spa.remind(target={"in_minutes": 1})
    spa.tick(minutes=1)
    (item,) = spa.rings
    spa.service.snooze(item["id"], 10)
    assert spa.store.unread_count(spa.now.isoformat()) == 0
    spa.tick(minutes=9)
    assert len(spa.rings) == 1
    spa.focus = FocusState(True, "busy")
    spa.tick(minutes=1)
    assert len(spa.rings) == 1 and spa.store.get_item(item["id"])["status"] == "unread"
    spa.focus = FocusState()
    spa.tick(seconds=15)
    spa.tick(seconds=15)
    assert [r["id"] for r in spa.rings] == [item["id"]] * 2


def test_a_snooze_that_meets_a_newer_ring_does_not_ring_twice(start: Any) -> None:
    spa = start()
    spa.remind(target={"every_minutes": 5})
    spa.tick(minutes=5)
    spa.service.snooze(spa.rings[0]["id"], 5)
    spa.focus = FocusState(True, "busy")
    spa.tick(minutes=5)
    spa.focus = FocusState()
    spa.tick(seconds=15)
    assert len(spa.rings) == 2 and spa.rings[-1]["id"] == spa.store.list_inbox()[0]["id"]


def test_a_snooze_also_ends_while_the_scheduler_runs_alone(start: Any) -> None:
    spa = start(tick_s=0.05)
    spa.remind(target={"in_minutes": 1})
    spa.tick(minutes=1)
    spa.service.snooze(spa.rings[0]["id"], 1)
    spa.now += MINUTE
    assert spa.service.start() and _wait(lambda: len(spa.rings) == 2)


# ---- the budget and what the companion confirmed ---------------------------------------------
def test_the_daily_budget_and_cooldown_survive_a_restart(start: Any) -> None:
    spa = start()
    for n in range(2):
        spa.feed(f"F{n}")
    spa.tick()
    spa.tick(minutes=1)
    assert len(spa.rings) == 2 and spa.service.gate.interrupts_today(spa.now) == 2
    again = start()
    again.now = spa.now
    assert again.service.gate.interrupts_today(again.now) == 2
    again.tick(minutes=1)
    assert again.rings == []  # each is within its cooldown
    again.feed("F2")
    again.feed("F3")
    again.tick(minutes=1)
    again.tick(minutes=1)
    assert len(again.rings) == 1  # three a day, whatever was restarted
    assert {i["wait_reason"] for i in again.service.inbox()["items"]} >= {"cooldown"}


def test_an_unconfirmed_notice_is_offered_again_and_counted_once(start: Any) -> None:
    spa = start(confirm_shown=True)
    spa.feed()
    spa.tick()
    spa.tick(minutes=1)
    (first,) = spa.rings  # the companion was closed: nobody confirmed it
    assert spa.service.gate.interrupts_today(spa.now) == 0
    spa.tick(seconds=30)
    assert len(spa.rings) == 1
    again = start(confirm_shown=True)
    again.now = spa.now
    again.service.redeliver()  # the companion connected
    assert [r["id"] for r in again.rings] == [first["id"]]
    assert again.service.presented([first["id"]]) == {"presented": [first["id"]]}
    assert again.service.presented([first["id"]]) == {"presented": []}  # a second window
    assert again.service.gate.interrupts_today(again.now) == 1
    again.service.redeliver()
    assert len(again.rings) == 1
    with pytest.raises(ValueError):
        again.service.presented("not a list")


def test_paused_or_replaced_offer_cannot_spend_the_interrupt_budget(start: Any) -> None:
    spa = start(confirm_shown=True)
    watch = spa.feed()
    spa.tick()
    spa.tick(minutes=1)
    [notice] = spa.rings
    assert spa.store.offers_open() == 1
    spa.service.set_paused(watch["id"], True)
    assert spa.store.offers_open() == 0
    assert spa.service.presented([notice["id"]]) == {"presented": []}
    assert spa.service.gate.interrupts_today(spa.now) == 0


def test_old_finished_notices_are_forgotten_but_reports_with_undo_stay(start: Any) -> None:
    spa = start()
    watch = spa.remind(target={"every_minutes": 1})
    for _ in range(3):
        spa.tick(minutes=1)
    read, unread, undo = (i["id"] for i in spa.store.list_inbox())
    for item in (read, undo):
        spa.store.mark_read(item)
    with spa.store._db as db:
        db.execute("UPDATE proactive_items SET created_at = '2026-01-01T00:00:00+00:00'")
        db.execute(
            "UPDATE proactive_items SET evidence_json = ? WHERE id = ?", ('{"undo_key": "k"}', undo)
        )
    assert spa.service.start()
    assert {i["id"] for i in spa.store.list_inbox(watch_id=watch["id"])} == {unread, undo}


# ---- a source that does not answer -----------------------------------------------------------
def test_a_blocked_source_delays_only_itself(start: Any) -> None:
    entered, release = threading.Event(), threading.Event()

    class Blocked(Feed):
        def check(
            self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
        ) -> Reading:
            entered.set()
            assert release.wait(20)
            return Reading(changed=True, cursor=1, title="Too late", fingerprint="late")

    spa = start(tick_s=0.02, source_timeout_s=0.3, sensors={"folder": Blocked(), "spa": Feed()})
    blocked = spa.feed()
    other = spa.service.create({"name": "News", "kind": "spa", "target": {}, "level": "suggest"})
    try:
        assert spa.service.start() and entered.wait(5)
        assert _wait(lambda: spa.store.get_state(other["id"])["cursor"] is not None)
        spa.remind(target={"every_minutes": 1})
        spa.now += MINUTE
        assert _wait(lambda: any(r["title"] == "Water" for r in spa.rings))
        assert _wait(lambda: spa.store.get_state(blocked["id"])["error_count"] == 1)
        assert len(spa.service._sources) == 1  # it is not started a second time meanwhile
    finally:
        release.set()
    assert _wait(lambda: not spa.service._sources)
    assert all(p["item"]["title"] != "Too late" for p in spa.notices)


def test_a_broken_reminder_does_not_silence_the_others(start: Any) -> None:
    spa = start(tick_s=0.02)
    good = spa.remind("Good")
    bad = spa.store.create_watch(
        name="Bad", kind="time", target={"at": "25:99"}, predicate={}, interval_s=60,
        level="suggest", status="active",
    )  # fmt: skip
    spa.now += MINUTE
    assert spa.service.start() and _wait(lambda: spa.rings)
    assert spa.rings[0]["watch_id"] == good["id"]
    assert _wait(lambda: spa.store.get_state(bad["id"])["paused_reason"] == "target_not_allowed")


def test_the_shown_limits_match_what_is_checked() -> None:
    limits = WatchService.source_limits()
    assert (limits["mcp"]["default_s"], limits["mcp"]["minimum_s"]) == (900, 300)
    assert (limits["page"]["default_s"], limits["page"]["minimum_s"]) == (3600, 900)
    assert limits["page"]["battery"] == "waits"
    assert (limits["time"]["battery"], limits["time"]["battery_multiplier"]) == ("exact", 1)
    service = SimpleNamespace(_interval=WatchService._interval)
    on_battery = PowerStatus(on_battery=True)
    for kind, seconds in (("time", 60), ("folder", 240)):
        watch = {"kind": kind, "interval_s": 60}
        assert service._interval(service, watch, on_battery) == seconds
