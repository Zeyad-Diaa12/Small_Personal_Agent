"""Proactive watches (ADR-0060): sensors, the anti-nagging gate and the scheduler. Offline."""

from __future__ import annotations

import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from spa_core.config import Settings
from spa_core.integrations.win32_system import FocusState, PowerStatus
from spa_core.services.sensors import (
    Fetched,
    FolderSensor,
    McpSensor,
    NoticeGate,
    PageSensor,
    ScheduleSensor,
    SpaEvents,
    SpaSensor,
    TargetRefused,
    in_quiet_hours,
)
from spa_core.services.sensors.http_sensor import MAX_PAGE_BYTES, page_text
from spa_core.services.watch_service import WatchService, effective_level
from spa_core.storage.audit import AuditLog
from spa_core.storage.watches import WatchStore
from spa_core.tools.base import Tool, object_schema, tool

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


# ---- helpers ---------------------------------------------------------------------------------
class Events:
    def __init__(self) -> None:
        self.items: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, method: str, params: dict[str, Any]) -> None:
        self.items.append((method, params))

    def methods(self) -> list[str]:
        return [m for m, _ in self.items]


def _sensor_for(tmp_path: Path, allowed: Path, settings: Settings | None = None) -> FolderSensor:
    return FolderSensor(
        lambda: list(settings.allowed_folders) if settings else [str(allowed)],
        forbidden=lambda: [tmp_path / "system"],
        own_data=lambda: tmp_path / "spa-data",
    )


@pytest.fixture
def allowed(tmp_path: Path) -> Path:
    folder = tmp_path / "ok"
    folder.mkdir()
    return folder


def _service(
    tmp_path: Path,
    allowed: Path,
    *,
    level: str = "notice",
    power: PowerStatus | None = None,
    focus: FocusState | None = None,
    busy: bool = False,
    **kw: Any,
) -> tuple[WatchService, Events, Settings]:
    settings = Settings(allowed_folders=[str(allowed)], proactivity_level=level)
    settings.quiet_hours_enabled = False
    events = Events()
    service = WatchService(
        WatchStore(tmp_path / "watches.db"),
        settings=lambda: settings,
        emit=events,
        audit=AuditLog(tmp_path / "audit.jsonl"),
        agent_busy=lambda: busy,
        power=lambda: power or PowerStatus(),
        focus=lambda: focus or FocusState(),
        sensors={"folder": _sensor_for(tmp_path, allowed, settings), **kw.pop("sensors", {})},
        clock=lambda: NOW,
        **kw,
    )
    return service, events, settings


def _folder_watch(service: WatchService, allowed: Path, **extra: Any) -> dict[str, Any]:
    return service.create(
        {"name": "Downloads", "kind": "folder", "target": {"path": str(allowed), "glob": "*.pdf"},
         "predicate": {"on": "added"}, "interval_s": 60, **extra}
    )  # fmt: skip


# ---- the gate --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("clock", "start", "end", "quiet"),
    [
        ("23:30", "22:00", "08:00", True),
        ("07:59", "22:00", "08:00", True),
        ("08:00", "22:00", "08:00", False),
        ("12:00", "22:00", "08:00", False),
        ("13:00", "12:00", "14:00", True),
        ("14:00", "12:00", "14:00", False),
        ("10:00", "10:00", "10:00", False),
    ],
)
def test_quiet_hours_wrap_around_midnight(clock: str, start: str, end: str, quiet: bool) -> None:
    hour, minute = (int(x) for x in clock.split(":"))
    local = datetime.now().astimezone().replace(hour=hour, minute=minute, second=0, microsecond=0)
    assert in_quiet_hours(local, start, end) is quiet


def test_gate_dedups_and_lets_a_new_change_interrupt() -> None:
    gate = NoticeGate()
    assert gate.decide({"last_fingerprint": "a"}, "a", now=NOW).action == "drop"
    assert gate.decide({"last_fingerprint": "a"}, "b", now=NOW).action == "interrupt"


def test_gate_cooldown_budget_focus_busy_and_demotion_keep_it_in_the_inbox() -> None:
    gate = NoticeGate()
    recent = (NOW - timedelta(minutes=10)).isoformat()
    assert gate.decide({"last_notified_at": recent}, "x", now=NOW).reasons == ("cooldown",)
    old = (NOW - timedelta(hours=2)).isoformat()
    assert gate.decide({"last_notified_at": old}, "x", now=NOW).action == "interrupt"
    assert gate.decide({"consecutive_dismissals": 3}, "x", now=NOW).reasons == ("demoted",)
    assert NoticeGate(focus_busy=lambda: "fullscreen").decide({}, "x", now=NOW).reasons == (
        "fullscreen",
    )
    assert NoticeGate(agent_busy=lambda: True).decide({}, "x", now=NOW).action == "inbox"
    for _ in range(3):
        gate.delivered(gate.decide({}, "x", now=NOW), NOW)
    assert gate.decide({}, "y", now=NOW).reasons == ("budget",)  # 3 interrupts a day
    assert gate.decide({}, "y", now=NOW + timedelta(days=1)).action == "interrupt"


def test_gate_quiet_hours_and_noise_breaker() -> None:
    gate = NoticeGate(noisy_after=3)
    quiet = (True, "00:00", "23:59")
    assert "quiet_hours" in gate.decide({}, "x", now=NOW, quiet=quiet).reasons
    noisy = gate.decide({"consecutive_matches": 2}, "x", now=NOW)
    assert (noisy.action, noisy.pause_reason) == ("inbox", "noisy")
    timer = gate.decide({"consecutive_matches": 9}, "x", now=NOW, may_flap=False)
    assert timer.pause_reason is None


# ---- sensors ---------------------------------------------------------------------------------
def test_folder_sensor_baseline_then_added_files(tmp_path: Path, allowed: Path) -> None:
    sensor = _sensor_for(tmp_path, allowed)
    target, predicate = {"path": str(allowed), "glob": "*.pdf"}, {"on": "added"}
    sensor.validate(target, predicate)
    (allowed / "old.pdf").write_text("x", encoding="utf-8")
    first = sensor.check(target, predicate, None, NOW)
    assert not first.changed  # the first look is only a baseline
    (allowed / "new.pdf").write_text("y", encoding="utf-8")
    (allowed / "skip.txt").write_text("z", encoding="utf-8")
    pending = sensor.check(target, predicate, first.cursor, NOW)
    assert not pending.changed  # first sight waits one more poll to settle
    second = sensor.check(target, predicate, pending.cursor, NOW)
    assert second.changed and second.evidence["added"] == ["new.pdf"]
    assert second.evidence["file"] == str(allowed / "new.pdf")
    assert not sensor.check(target, predicate, second.cursor, NOW).changed


@pytest.mark.parametrize("where", ["outside", "secret", "own", "system"])
def test_folder_sensor_refuses_targets_it_may_not_watch(
    tmp_path: Path, allowed: Path, where: str
) -> None:
    sensor = FolderSensor(
        lambda: [str(tmp_path)],  # everything below tmp_path is "allowed" here
        forbidden=lambda: [tmp_path / "system"],
        own_data=lambda: tmp_path / "spa-data",
    )
    path = {
        "outside": tmp_path.parent / "elsewhere",
        "secret": tmp_path / ".ssh",
        "own": tmp_path / "spa-data" / "skills",
        "system": tmp_path / "system" / "drivers",
    }[where]
    with pytest.raises(TargetRefused):
        sensor.validate({"path": str(path)}, {})


def test_schedule_sensor_time_of_day_fires_once_a_day() -> None:
    sensor = ScheduleSensor()
    local = NOW.astimezone()
    at = (local - timedelta(minutes=5)).strftime("%H:%M")
    if at > local.strftime("%H:%M"):  # 5 minutes before was yesterday: move on to a safe time
        at = "00:00"
    target = {"at": at, "label": "Stretch"}
    sensor.validate(target, {})
    baseline = sensor.check(target, {}, None, NOW)
    assert not baseline.changed  # created after today's time: it waits for tomorrow
    tomorrow = NOW + timedelta(days=1)
    fired = sensor.check(target, {}, baseline.cursor, tomorrow)
    assert fired.changed and fired.title == "Stretch"
    assert not sensor.check(target, {}, fired.cursor, tomorrow + timedelta(minutes=1)).changed
    with pytest.raises(TargetRefused):
        sensor.validate({"every_s": 5}, {})


def test_schedule_sensor_interval_and_once() -> None:
    sensor = ScheduleSensor()
    every = {"every_s": 600}
    base = sensor.check(every, {}, None, NOW)
    assert not base.changed
    assert sensor.check(every, {}, base.cursor, NOW + timedelta(minutes=11)).changed
    once = {"once_at": (NOW + timedelta(hours=1)).isoformat()}
    assert not sensor.check(once, {}, None, NOW).changed
    fired = sensor.check(once, {}, None, NOW + timedelta(hours=2))
    assert fired.changed
    assert not sensor.check(once, {}, fired.cursor, NOW + timedelta(hours=3)).changed


def test_spa_sensor_sees_only_events_after_its_baseline() -> None:
    events = SpaEvents()
    sensor = SpaSensor(events)
    target = {"event": "update_ready"}
    events.post("update_ready", "0.9", "Old update")
    base = sensor.check(target, {}, None, NOW)
    assert not base.changed
    events.post("download_finished", "m", "Model downloaded")
    assert not sensor.check(target, {}, base.cursor, NOW).changed
    events.post("update_ready", "1.0", "SPA 1.0 is ready")
    got = sensor.check(target, {}, base.cursor, NOW)
    assert got.changed and got.title == "SPA 1.0 is ready"
    with pytest.raises(TargetRefused):
        sensor.validate({"event": "anything"}, {})


def _mcp_tool(risk: str, result: list[str], egress: str | None = None) -> Tool:
    t = tool(
        "news", "Latest news", object_schema([]), risk=risk,
        run=lambda a: result[0], data_egress=egress,
    )  # fmt: skip
    t.source, t.server_identity, t.remote_name = "Feeds", "stdio:feeds", "news"
    return t


def test_mcp_sensor_needs_a_reviewed_contract_even_for_local_read_hints() -> None:
    result = ["one"]
    read = _mcp_tool("read_only", result)
    sensor = McpSensor(lambda name: read if name == read.permission_key else None)
    target = {"tool": read.permission_key, "arguments": {}}
    with pytest.raises(TargetRefused, match="foreground only"):
        sensor.validate(target, {})
    writer = _mcp_tool("reversible", result)
    with pytest.raises(TargetRefused, match="foreground only"):
        McpSensor(lambda name: writer).validate(target, {})
    sends = _mcp_tool("read_only", result, egress="remote")
    with pytest.raises(TargetRefused, match="foreground only"):
        McpSensor(lambda name: sends).validate(target, {})


# ---- the page sensor, on 127.0.0.1 only --------------------------------------------------------
class _Page(BaseHTTPRequestHandler):
    body = b""
    etag = '"v1"'
    seen: ClassVar[list[dict[str, str]]] = []

    def do_GET(self) -> None:
        type(self).seen.append({k.lower(): v for k, v in self.headers.items()})
        if self.headers.get("If-None-Match") == type(self).etag:
            self.send_response(304)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("ETag", type(self).etag)
        self.send_header("Set-Cookie", "track=1")
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def page_server() -> Iterator[tuple[str, type[_Page]]]:
    handler = type("Page", (_Page,), {"seen": [], "body": b"", "etag": '"v1"'})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/page", handler
    finally:
        server.shutdown()
        server.server_close()


def _loopback_fetch(url: str, headers: dict[str, str], limit: int) -> Fetched:
    """A test stand-in for net_guard's fetch: 127.0.0.1 only, no proxy, no cookies."""
    assert url.startswith("http://127.0.0.1:")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=5) as r:  # noqa: S310
            got = {k.lower(): v for k, v in r.headers.items()}
            return Fetched(int(r.status), got, r.read(limit))
    except urllib.error.HTTPError as exc:
        return Fetched(exc.code, {}, b"")


def _loopback_rule(url: str) -> None:
    if not url.startswith("http://127.0.0.1:"):
        raise TargetRefused("test pages only")


def test_page_sensor_conditional_get_text_and_no_cookies(
    page_server: tuple[str, type[_Page]],
) -> None:
    url, page = page_server
    sensor = PageSensor(fetch=_loopback_fetch, url_rule=_loopback_rule)
    page.body = (
        b"<html><head><style>x{}</style></head>"
        b"<body>Price <b>10</b><script>bad()</script></body></html>"
    )
    target, predicate = {"url": url}, {"contains": "price"}
    base = sensor.check(target, predicate, None, NOW)
    assert not base.changed and base.cursor["etag"] == '"v1"'
    same = sensor.check(target, predicate, base.cursor, NOW)  # answered 304
    assert not same.changed and page.seen[-1].get("if-none-match") == '"v1"'
    assert all("cookie" not in h for h in page.seen)
    page.etag, page.body = '"v2"', b"<p>Price 12</p>"
    moved = sensor.check(target, {}, base.cursor, NOW)
    assert moved.changed and "Price 12" in moved.evidence["excerpt"]
    assert "bad()" not in moved.evidence["excerpt"]


def test_page_text_and_size_cap() -> None:
    html = b"<div>Hello<script>alert(1)</script><style>p{}</style> there</div>"
    assert page_text(html, "text/html") == "Hello there"
    assert MAX_PAGE_BYTES == 256 * 1024


def test_page_sensor_public_rule_refuses_plain_http_and_local_addresses() -> None:
    sensor = PageSensor()
    with pytest.raises(TargetRefused, match="https"):
        sensor.validate({"url": "http://example.com/"}, {})
    with pytest.raises(TargetRefused):
        sensor.validate({"url": "https://127.0.0.1/"}, {})
    with pytest.raises(TargetRefused):
        sensor.validate({"url": "https://user:pw@example.com/"}, {})


# ---- the service -----------------------------------------------------------------------------
def test_no_thread_while_proactivity_is_off(tmp_path: Path, allowed: Path) -> None:
    service, _, settings = _service(tmp_path, allowed, level="off")
    assert service.start() is False and not service.running
    _folder_watch(service, allowed)
    assert service.tick() == 0
    settings.proactivity_level = "notice"
    assert service.start() is True and service.running
    settings.proactivity_level = "off"
    service.reconcile()
    assert not service.running


def test_a_quiet_tick_emits_nothing_and_a_change_emits_notice(
    tmp_path: Path, allowed: Path
) -> None:
    service, events, _ = _service(tmp_path, allowed)
    watch = _folder_watch(service, allowed)
    events.items.clear()
    assert service.tick() == 1  # baseline
    assert service.tick(NOW + timedelta(minutes=5)) == 1  # nothing new
    assert events.items == []  # no event on a quiet check: idle timers stay untouched
    (allowed / "invoice.pdf").write_text("x", encoding="utf-8")
    service.tick(NOW + timedelta(minutes=10))
    assert events.items == []  # first sight settles before notifying
    service.tick(NOW + timedelta(minutes=15))
    assert events.methods() == ["notice.created", "inbox.changed"]
    notice = events.items[0][1]
    assert notice["interrupt"] is False and notice["unread_count"] == 1
    assert notice["item"]["watch_id"] == watch["id"]
    assert "invoice.pdf" in notice["item"]["summary"]
    events.items.clear()
    service.tick(NOW + timedelta(minutes=20))
    assert events.items == []


def test_battery_stretches_intervals_and_holds_page_watches(tmp_path: Path, allowed: Path) -> None:
    fetched: list[str] = []

    def fetch(url: str, headers: dict[str, str], limit: int) -> Fetched:
        fetched.append(url)
        return Fetched(200, {}, b"hello")

    page = PageSensor(fetch=fetch, url_rule=lambda url: None)
    service, _, _ = _service(
        tmp_path, allowed, power=PowerStatus(on_battery=True), sensors={"page": page}
    )
    folder = _folder_watch(service, allowed)
    service.create({"kind": "page", "target": {"url": "https://example.org/"}, "name": "P"})
    service.tick()
    assert fetched == []  # page watches wait for the charger
    state = service.describe(service.get(folder["id"]))
    next_at = datetime.fromisoformat(state["next_check_at"])
    assert next_at - NOW == timedelta(seconds=60 * 4)


def test_target_is_checked_again_before_every_poll(tmp_path: Path, allowed: Path) -> None:
    service, events, settings = _service(tmp_path, allowed)
    watch = _folder_watch(service, allowed)
    settings.allowed_folders = []  # the user removed the folder from the allowed ones
    events.items.clear()
    service.tick()
    assert events.items == [
        ("watch.status", {"watch_id": watch["id"], "status": "paused",
                          "paused_reason": "target_not_allowed"})
    ]  # fmt: skip
    assert service.tick(NOW + timedelta(hours=1)) == 0


def test_creating_a_watch_on_a_secret_folder_is_refused(tmp_path: Path, allowed: Path) -> None:
    service, _, _ = _service(tmp_path, allowed)
    with pytest.raises(ValueError, match="secrets"):
        service.create({"kind": "folder", "target": {"path": str(allowed / ".ssh")}})
    with pytest.raises(ValueError, match="rehearsal"):
        _folder_watch(service, allowed, level="act")


def test_kill_switch_pauses_every_check(tmp_path: Path, allowed: Path) -> None:
    service, events, _ = _service(tmp_path, allowed)
    watch = _folder_watch(service, allowed)
    events.items.clear()
    service.pause_all()
    assert events.items == [
        ("watch.status", {"watch_id": watch["id"], "status": "paused",
                          "paused_reason": "kill_switch"})
    ]  # fmt: skip
    assert service.tick() == 0
    assert service.list()["watches"][0]["paused_reason"] == "kill_switch"
    service.resume_all()
    assert service.tick() == 1


def test_focus_and_busy_suppress_interrupts_but_fill_the_inbox(
    tmp_path: Path, allowed: Path
) -> None:
    service, events, _ = _service(
        tmp_path, allowed, level="suggest", focus=FocusState(True, "fullscreen")
    )
    _folder_watch(service, allowed, level="suggest")
    service.tick()
    (allowed / "a.pdf").write_text("x", encoding="utf-8")
    service.tick(NOW + timedelta(minutes=5))  # pending settle
    service.tick(NOW + timedelta(minutes=10))  # settled
    notice = events.items[-2][1]
    assert notice["interrupt"] is False and notice["unread_count"] == 1


def test_repeated_errors_and_flapping_hold_a_watch(tmp_path: Path, allowed: Path) -> None:
    service, events, _ = _service(tmp_path, allowed)
    watch = _folder_watch(service, allowed)
    for i in range(8):  # baseline + pending + 6 consecutive settled matches
        (allowed / f"f{i}.pdf").write_text("x", encoding="utf-8")
        service.tick(NOW + timedelta(minutes=2 * i))
    statuses = [p for m, p in events.items if m == "watch.status"]
    assert statuses[-1] == {"watch_id": watch["id"], "status": "paused", "paused_reason": "noisy"}
    resumed = service.set_paused(watch["id"], False)
    assert resumed["paused_reason"] is None

    gone = tmp_path / "ok" / "sub"
    gone.mkdir()
    second = service.create({"kind": "folder", "target": {"path": str(gone)}, "name": "Sub"})
    gone.rmdir()
    for i in range(5):
        service.tick(NOW + timedelta(hours=1, minutes=10 * i))
    assert service.describe(service.get(second["id"]))["paused_reason"] == "errors"


def test_dry_run_stores_nothing_and_masks_its_egress(tmp_path: Path, allowed: Path) -> None:
    page = PageSensor(fetch=lambda u, h, n: Fetched(200, {}, b"ok"), url_rule=lambda u: None)
    service, _, _ = _service(
        tmp_path,
        allowed,
        sensors={"page": page},
        mask=lambda text: text.replace("secret123", "•••"),
        profile_values=lambda: ("Zorblax",),
    )
    watch = service.create(
        {"kind": "page", "name": "P", "target": {"url": "https://example.org/zorblax/secret123"}}
    )
    result = service.test_watch(watch["id"])
    assert result["ok"] and result["baseline"] is True
    assert result["egress"]["destination"] == "example.org"
    assert "secret123" not in result["egress"]["url"]
    assert result["egress"]["cookies"] is False
    assert result["egress"]["mentions_your_data"] is True
    assert (service._store.get_state(watch["id"]) or {}).get("cursor") is None


def test_inbox_snooze_dismiss_and_demotion(tmp_path: Path, allowed: Path) -> None:
    service, events, _ = _service(tmp_path, allowed, level="suggest")
    watch = _folder_watch(service, allowed, level="suggest")
    service.tick()
    items = []
    for i in range(4):
        (allowed / f"d{i}.pdf").write_text("x", encoding="utf-8")
        base = NOW + timedelta(hours=2 * (i + 1))
        service.tick(base)  # pending settle
        service.tick(base + timedelta(minutes=5))  # settled
        items.append(events.items[-2][1])
        if i < 3:
            assert service.dismiss(items[-1]["item"]["id"])["dismissed"]
    assert items[0]["interrupt"] is True
    assert items[-1]["interrupt"] is False  # three dismissals in a row: inbox only
    assert service.describe(service.get(watch["id"]))["consecutive_dismissals"] == 3
    snoozed = service.snooze(items[-1]["item"]["id"], 30)
    assert snoozed["snoozed"] is True
    with pytest.raises(ValueError):
        service.snooze(items[-1]["item"]["id"], 0)


def test_effective_level_never_exceeds_the_global_one() -> None:
    assert effective_level("act", "notice") == "notice"
    assert effective_level("suggest", "act") == "suggest"
    assert effective_level("notice", "off") == "off"


def test_a_changed_routine_drops_act_back_to_suggest(tmp_path: Path, allowed: Path) -> None:
    service, _, _ = _service(tmp_path, allowed, level="act")
    watch = _folder_watch(service, allowed, level="suggest")
    assert service._store.save_rehearsal(watch["id"], watch["revision"], "rehearsal")
    acting = service.approve_act(watch["id"], watch["revision"])
    assert acting["level"] == "act"
    moved = service.update(watch["id"], {"target": {"path": str(allowed), "glob": "*.txt"}})
    assert moved["level"] == "suggest"
    renamed = service.update(watch["id"], {"name": "Renamed"})
    assert renamed["level"] == "suggest"
