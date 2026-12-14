"""What may start, change or remove an automation (ADR-0065, plan step 1A). Offline."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.config import Settings
from spa_core.integrations.win32_system import FocusState, PowerStatus
from spa_core.policy import Decision
from spa_core.services.sensors import Reading, TargetRefused
from spa_core.services.sensors.base import fingerprint
from spa_core.services.watch_service import MAX_WATCHES, WatchService
from spa_core.storage.audit import AuditLog
from spa_core.storage.watches import WatchConflict, WatchStore
from spa_core.tools.builtin.watches import watch_tools

NOW = datetime(2026, 12, 14, 10, 0, 59, tzinfo=UTC)


class Folder:
    """A folder source that finds something new on every check, or refuses its target."""

    kind = "folder"

    def __init__(self) -> None:
        self.refused = ""
        self.checks = 0

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        if self.refused:
            raise TargetRefused(self.refused)

    def egress(self, target: dict[str, Any]) -> None:
        return None

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        self.checks += 1
        return Reading(
            changed=cursor is not None, cursor=self.checks, title="New file",
            fingerprint=fingerprint("folder", str(self.checks)),
        )  # fmt: skip


@pytest.fixture
def spa(tmp_path: Path) -> Any:
    clock = [NOW]
    settings = Settings(allowed_folders=[str(tmp_path)], proactivity_level="suggest")
    settings.quiet_hours_enabled = False
    store = WatchStore(tmp_path / "watches.db")
    events: list[tuple[str, dict[str, Any]]] = []
    folder = Folder()
    service = WatchService(
        store, settings=lambda: settings, emit=lambda m, p: events.append((m, p)),
        audit=AuditLog(tmp_path / "audit.jsonl"), power=PowerStatus, focus=FocusState,
        sensors={"folder": folder}, clock=lambda: clock[0],
    )  # fmt: skip

    def tick(**later: float) -> int:
        clock[0] += timedelta(**later)
        return service.tick(clock[0])

    yield SimpleNamespace(
        service=service, store=store, settings=settings, events=events, clock=clock,
        folder=folder, tick=tick, path=tmp_path,
        notices=lambda: [p for m, p in events if m == "notice.created"],
    )  # fmt: skip
    service.stop()
    store.close()


def _time(
    spa: Any, *, status: str = "active", name: str = "Water", **target: Any
) -> dict[str, Any]:
    return spa.service.create({"name": name, "kind": "time", "target": target}, status=status)


def _folder(spa: Any, **extra: Any) -> dict[str, Any]:
    return spa.service.create(
        {"name": "Files", "kind": "folder", "target": {"path": str(spa.path)}, **extra}
    )


# ---- a proposal starts only through its approval ---------------------------------------------
def test_pause_and_resume_never_start_a_proposal(spa: Any) -> None:
    watch = _time(spa, status="proposed", every_minutes=1)
    before = spa.store.get_watch(watch["id"])
    for attempt in (
        lambda: spa.service.set_paused(watch["id"], True),
        lambda: spa.service.set_paused(watch["id"], False),
        lambda: spa.service.update(watch["id"], {"name": "Other", "enabled": False}),
        lambda: spa.service.update(watch["id"], {"enabled": True}),
        lambda: spa.store.update_watch(watch["id"], status="paused"),
        lambda: spa.store.update_watch(watch["id"], status="active"),
    ):
        with pytest.raises(ValueError, match="Approve or discard"):
            attempt()
    assert spa.store.get_watch(watch["id"]) == before  # a refusal changes nothing
    assert spa.tick(minutes=5) == 0 and spa.notices() == []


@pytest.mark.parametrize(
    "extra",
    [
        {"predicate": {"routine": [{"tool": "write_file", "args": {}}]}},
        {"condition": {"routine": [{"tool": "write_file", "args": {}}]}},
        {"predicate": {"approved": True}},
        {"target": {"every_s": 60, "cursor": 1}},
        {"target": {"every_s": 60, "label": {"hidden": 1}}},
        {"name": {"hidden": 1}},
        {"instruction": ["hidden"]},
        {"grant_mcp_read": True},
        {"state": {"cursor": 1}},
        {"level": "act"},
    ],
)
def test_a_proposal_carries_only_what_its_review_shows(spa: Any, extra: dict[str, Any]) -> None:
    proposal = {"name": "Water", "kind": "time", "target": {"every_s": 60}, "status": "proposed"}
    with pytest.raises(ValueError):
        spa.service.create({**proposal, **extra})
    with pytest.raises(ValueError):
        spa.service.propose({**{k: v for k, v in proposal.items() if k != "status"}, **extra})
    assert spa.store.list_watches() == [] and spa.events == []


def test_an_edit_cannot_slip_a_routine_or_unknown_field_into_a_proposal(spa: Any) -> None:
    watch = _time(spa, status="proposed", every_minutes=1)
    before = spa.store.get_watch(watch["id"])
    for change in (
        {"predicate": {"routine": [{"tool": "write_file", "args": {}}]}},
        {"predicate": {"cursor": 1}},
        {"target": {"every_s": 60, "grant": "x"}},
        {"level": "act"},
    ):
        with pytest.raises(ValueError):
            spa.service.update(watch["id"], change)
    assert spa.store.get_watch(watch["id"]) == before


def test_an_older_watch_keeps_a_field_it_already_has(spa: Any) -> None:
    old = spa.store.create_watch(
        name="Old", kind="folder", target={"path": str(spa.path)}, interval_s=60,
        predicate={"on": "added", "kept": 1}, level="notice", status="active",
    )  # fmt: skip
    assert spa.service.update(old["id"], {"predicate": {"on": "any", "kept": 1}})["revision"] == 2


def test_approval_keeps_the_proposed_delivery_and_happens_once(spa: Any) -> None:
    loud = _time(spa, status="proposed", every_minutes=1)
    quiet = spa.service.create(
        {"name": "Q", "kind": "time", "target": {"every_s": 60}, "level": "notice"},
        status="proposed",
    )
    assert loud["level"] == "suggest"  # a reminder rings unless the user chose Inbox only
    with ThreadPoolExecutor(4) as pool:
        clicks = [pool.submit(spa.service.approve_proposal, loud["id"]) for _ in range(4)]
    won = [c.result() for c in clicks if c.exception() is None]
    assert len(won) == 1 and won[0]["level"] == "suggest" and won[0]["status"] == "active"
    assert spa.service.approve_proposal(quiet["id"])["level"] == "notice"


def test_approval_is_bound_to_the_version_shown(spa: Any) -> None:
    shown = _time(spa, status="proposed", every_minutes=1)
    spa.service.update(shown["id"], {"name": "Renamed"})
    with pytest.raises(WatchConflict, match="Renamed") as refused:
        spa.service.approve_proposal(shown["id"], expected_version=shown["version"])
    fresh = refused.value.current
    assert fresh is not None and fresh["name"] == "Renamed"
    assert spa.store.get_watch(shown["id"])["status"] == "proposed"
    approved = spa.service.approve_proposal(shown["id"], expected_version=fresh["version"])
    assert approved["status"] == "active"


# ---- versions --------------------------------------------------------------------------------
def test_every_visible_change_gets_a_new_version_and_polling_does_not(spa: Any) -> None:
    watch = _folder(spa)
    version = watch["version"]
    for _ in range(3):
        assert spa.tick(minutes=6) == 1
    assert spa.notices()
    assert spa.service.get(watch["id"])["version"] == version  # an open edit stays valid
    seen = {version}
    for change in ({"name": "N"}, {"level": "suggest"}, {"interval_s": 600}, {"enabled": False}):
        done = spa.service.update(watch["id"], change)
        assert done["version"] not in seen
        seen.add(done["version"])


def test_only_one_of_two_simultaneous_edits_wins(spa: Any) -> None:
    watch = _time(spa, every_minutes=5)
    shown = watch["version"]
    barrier = threading.Barrier(2)

    def edit(name: str) -> dict[str, Any]:
        barrier.wait(5)
        return spa.service.update(watch["id"], {"name": name, "expected_version": shown})

    with ThreadPoolExecutor(2) as pool:
        edits = [pool.submit(edit, name) for name in ("A", "B")]
    failed = [e.exception() for e in edits if e.exception()]
    assert len(failed) == 1 and isinstance(failed[0], WatchConflict)
    (winner,) = [e.result() for e in edits if not e.exception()]
    assert spa.service.get(watch["id"])["name"] == winner["name"]
    stale = spa.store.update_watch(watch["id"], expected_version=shown, name="C")
    assert stale is None and spa.service.get(watch["id"])["name"] == winner["name"]
    for wrong in ("1", True, 1.0):
        with pytest.raises(ValueError, match="whole number"):
            spa.service.update(watch["id"], {"name": "C", "expected_version": wrong})
        with pytest.raises(ValueError, match="whole number"):
            spa.service.delete(watch["id"], expected_version=wrong)


def test_a_rename_keeps_the_next_ring_and_the_act_approval(spa: Any) -> None:
    spa.settings.proactivity_level = "act"
    watch = _time(spa, every_minutes=10)
    spa.tick(minutes=4)
    assert spa.store.save_rehearsal(watch["id"], watch["revision"], "rehearsal")
    acting = spa.service.approve_act(watch["id"], watch["revision"], "rehearsal")
    state = spa.store.get_state(watch["id"])
    renamed = spa.service.update(watch["id"], {"name": "Drink"})
    assert renamed["target"]["label"] == "Drink"  # the ring says the new name
    assert (renamed["level"], renamed["revision"]) == ("act", acting["revision"])
    assert renamed["approved_dry_run_hash"] == "rehearsal"
    assert renamed["version"] > acting["version"]
    assert spa.store.get_state(watch["id"])["cursor"] == state["cursor"]
    assert renamed["next_due_at"] == (NOW + timedelta(minutes=10)).isoformat()


def test_pause_preserves_approved_routine_but_invalidates_queued_work(spa: Any) -> None:
    watch = _time(spa, every_minutes=10)
    assert spa.store.save_rehearsal(watch["id"], watch["revision"], "verified")
    acting = spa.service.approve_act(watch["id"], watch["revision"], "verified")
    paused = spa.service.set_paused(watch["id"], True)
    resumed = spa.service.set_paused(watch["id"], False)
    assert resumed["level"] == "act" and resumed["approved_dry_run_hash"] == "verified"
    assert acting["revision"] < paused["revision"] < resumed["revision"]
    changed = spa.service.update(watch["id"], {"target": {"every_minutes": 5}})
    assert changed["level"] == "suggest" and not changed["approved_dry_run_hash"]


# ---- removal ---------------------------------------------------------------------------------
def _remove_tool(spa: Any) -> Any:
    tools = watch_tools(lambda: spa.service, lambda: (False, ""))
    return next(tool for tool in tools if tool.name == "remove_watch")


def test_a_rename_while_the_removal_is_confirmed_stops_it(spa: Any) -> None:
    watch = _time(spa, every_minutes=5)
    remove = _remove_tool(spa)
    plan = remove.prepare({"watch": "Water"})
    assert plan["_id"] == watch["id"]  # the whole id, not the short one shown
    spa.service.update(watch["id"], {"name": "Pills"})
    with pytest.raises(Exception, match=r"changed since.*Pills"):
        remove.run(plan)
    assert spa.store.get_watch(watch["id"]) is not None
    remove.run(remove.prepare({"watch": "Pills"}))
    assert spa.store.get_watch(watch["id"]) is None
    with pytest.raises(Exception, match="no longer exists"):
        remove.run(plan)
    assert spa.service.delete(watch["id"]) == {"deleted": False}  # a second click is harmless


def test_removal_asks_whatever_the_user_set(spa: Any, check: Any) -> None:
    _time(spa, every_minutes=5)
    remove = _remove_tool(spa)
    plan = remove.prepare({"watch": "Water"})
    key = remove.permission_key
    for mode in ("manual", "auto"):
        for overrides in ({}, {key: "read_only"}):
            decision: Decision = check(
                remove, plan, mode=mode, tool_approvals={key: "never"}, overrides=overrides
            )
            assert (decision.action, decision.scopes) == ("ask", ("once",)), decision
            assert decision.rule == "ask_automation_removal"
    assert check(remove, plan, tool_approvals={key: "never"}, initiator="watch").action == "deny"


def test_an_unclear_id_or_name_is_refused_with_ids_that_differ(
    spa: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = iter(["abcdef12" + "0" * 24, "abcdef12" + "1" * 24, "f" * 32])
    monkeypatch.setattr("uuid.uuid4", lambda: SimpleNamespace(hex=next(ids)))
    first, second = _time(spa, every_minutes=1), _time(spa, name="Tea", every_minutes=2)
    _time(spa, name=first["id"], every_minutes=3)  # a name that is another watch's id
    shown = {w["name"]: w["id"] for w in spa.service.overview()}
    assert shown["Water"] != shown["Tea"]
    with pytest.raises(ValueError, match="Several") as unclear:
        spa.service.find("abcdef12")
    assert shown["Water"] in str(unclear.value) and shown["Tea"] in str(unclear.value)
    assert spa.service.find(shown["Tea"])["id"] == second["id"]
    assert spa.service.find(first["id"])["id"] == first["id"]  # a whole id is never unclear


# ---- pausing, holds and finished reminders ---------------------------------------------------
def test_a_finished_reminder_comes_back_only_with_a_new_time(spa: Any) -> None:
    watch = _time(spa, in_minutes=1)
    assert spa.tick(minutes=1) == 1 and len(spa.notices()) == 1
    done = spa.service.describe(spa.service.get(watch["id"]))
    assert (done["lifecycle"], done["next_due_at"]) == ("completed", None)
    assert spa.service.overview()[0]["status"] == "completed"
    assert _remove_tool(spa).prepare({"watch": "Water"})["status"] == "completed"
    spa.service.set_paused(watch["id"], True)
    with pytest.raises(ValueError, match="has fired"):
        spa.service.set_paused(watch["id"], False)
    for change in ({"name": "Tea"}, {"predicate": {"urgent": True}}, {"interval_s": 30}):
        assert spa.service.update(watch["id"], change)["lifecycle"] == "completed"
    with pytest.raises(ValueError, match="passed"):
        spa.service.update(watch["id"], {"target": {"at": NOW.isoformat()}, "enabled": True})
    again = spa.service.update(watch["id"], {"target": {"in_minutes": 5}, "enabled": True})
    assert (again["lifecycle"], again["paused_reason"]) == ("active", None)
    assert spa.tick(minutes=5) == 1 and len(spa.notices()) == 2


def test_resume_checks_the_cause_of_a_hold_again(spa: Any) -> None:
    watch = _folder(spa)
    spa.folder.refused = "That folder is not allowed."
    assert spa.tick() == 1
    assert spa.service.describe(spa.service.get(watch["id"]))["lifecycle"] == "held"
    with pytest.raises(ValueError, match="not allowed"):
        spa.service.set_paused(watch["id"], False)
    paused = spa.service.set_paused(watch["id"], True)
    assert paused["paused_reason"] == "target_not_allowed"  # a pause does not hide the problem
    with pytest.raises(ValueError, match="not allowed"):
        spa.service.set_paused(watch["id"], False)
    assert spa.store.get_watch(watch["id"])["status"] == "paused"
    spa.folder.refused = ""
    assert spa.service.set_paused(watch["id"], False)["lifecycle"] == "active"


def test_approving_act_never_starts_a_paused_or_finished_watch(spa: Any) -> None:
    spa.settings.proactivity_level = "act"
    watch = _folder(spa)
    paused = spa.service.set_paused(watch["id"], True)
    assert spa.store.save_rehearsal(watch["id"], paused["revision"], "rehearsal")
    with pytest.raises(ValueError, match="Resume"):
        spa.service.approve_act(watch["id"], paused["revision"], "rehearsal")
    assert spa.store.approve_act(watch["id"], revision=paused["revision"]) is None
    assert spa.store.get_watch(watch["id"])["status"] == "paused"


def test_finished_reminders_do_not_use_up_the_limit(spa: Any) -> None:
    for n in range(MAX_WATCHES):
        _time(spa, name=f"R{n}", in_minutes=1)
    with pytest.raises(ValueError, match="at most"):
        _time(spa, in_minutes=1)
    spa.tick(minutes=1)
    assert _time(spa, in_minutes=1)["lifecycle"] == "active"


# ---- unfinished checks -----------------------------------------------------------------------
@pytest.mark.parametrize("change", ["stop", "off", "halt", "pause", "edit", "delete"])
def test_a_check_that_ends_late_publishes_nothing(spa: Any, change: str) -> None:
    watch = _folder(spa)
    spa.tick()  # the baseline
    entered, release = threading.Event(), threading.Event()
    check = spa.folder.check

    def slow(*args: Any) -> Reading:
        entered.set()
        assert release.wait(10)
        return check(*args)

    spa.folder.check = slow
    service = spa.service
    service._tick_s = 0.02
    spa.clock[0] += timedelta(minutes=10)
    spa.events.clear()
    assert service.start() and entered.wait(5)
    (worker,) = [run.thread for run in service._sources.values()]
    if change == "stop":
        service.stop(timeout_s=0.1)
        service.start()  # a new scheduler must not let the old worker speak
    elif change == "off":
        spa.settings.proactivity_level = "off"
    elif change == "halt":
        service.pause_all()
    elif change == "pause":
        service.set_paused(watch["id"], True)
    elif change == "edit":
        service.update(watch["id"], {"target": {"path": str(spa.path), "glob": "*.md"}})
    else:
        service.delete(watch["id"])
    spa.folder.check = lambda *args: Reading(changed=False, cursor=1)
    release.set()
    worker.join(5)
    assert not worker.is_alive()
    assert spa.notices() == [] and spa.store.list_inbox() == []


def test_restart_marks_uncertain_work_without_replaying_it(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    store = WatchStore(path)
    watch = store.create_watch(
        name="Local",
        kind="time",
        target={"every_s": 3600},
        predicate={},
        interval_s=60,
        level="notice",
        status="active",
    )
    for kind in ("local", "routine"):
        store.commit_check(
            watch["id"],
            watch["revision"],
            state={},
            item={
                "fingerprint": kind,
                "title": kind,
                "summary": "Scheduled task pending.",
                "source_label": "Local",
                "evidence": {"scheduled_analysis": kind == "local"},
            },
            act_triggers=[(kind, {})] if kind == "routine" else None,
        )
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE watch_act_triggers SET status='claimed'")
    db.close()
    store = WatchStore(path)
    assert len(store.list_inbox()) == 2
    assert all("interrupted" in item["summary"] for item in store.list_inbox())
    store.close()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT status FROM watch_act_triggers").fetchone() == ("interrupted",)
    db.close()


# ---- older data ------------------------------------------------------------------------------
def test_an_older_database_gains_versions_and_keeps_its_watches(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    store = WatchStore(path)
    watch = store.create_watch(
        name="Old", kind="time", target={"every_s": 60}, predicate={}, interval_s=60,
        level="notice", status="active",
    )  # fmt: skip
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER watch_version")
        db.execute("ALTER TABLE watches DROP COLUMN version")
        db.execute("DROP TABLE interrupt_charges")
        for column in ("offered_at", "presented_at", "wait_reason"):
            db.execute(f"ALTER TABLE proactive_items DROP COLUMN {column}")
    db.close()
    for _ in range(2):  # opening it again changes nothing more
        store = WatchStore(path)
        kept = store.get_watch(watch["id"])
        assert kept == {**watch, "version": 1}
        store.close()
