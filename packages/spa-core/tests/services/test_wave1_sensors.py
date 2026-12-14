"""Wave 1 sensor hardening (ADR-0060, ADR-0061): settled folder batches, restart-safe SPA
event keys, two-layer diffing for MCP and page watches, and reflexes learning from Summon.
Offline: no network, files only in a temporary folder."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.reflex import ReflexCompiler
from spa_core.agent.state import TaskRun
from spa_core.services.sensors import (
    SPA_EVENTS,
    Fetched,
    FolderSensor,
    McpSensor,
    PageSensor,
    SensorError,
    SpaEvents,
    SpaSensor,
    TargetRefused,
)
from spa_core.services.sensors.base import (
    MAX_SEEN_IDS,
    MAX_SEEN_LINES,
    diff_items,
    diff_lines,
    find_items,
    item_id,
)
from spa_core.services.sensors.fs_sensor import MAX_BATCH, is_temporary
from spa_core.services.sensors.http_sensor import page_lines, page_text, strip_noise
from spa_core.services.sensors.spa_sensor import cursor_key
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools import builtin_tools
from spa_core.tools.base import Tool, object_schema, tool

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
TASK_EVENTS = ("task_unsure", "task_stopped", "task_failed", "task_waiting")


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "spa-data"))


@pytest.fixture
def allowed(tmp_path: Path) -> Path:
    folder = tmp_path / "ok"
    folder.mkdir()
    return folder


# ---- folder watches ----------------------------------------------------------------------------
def _folder(tmp_path: Path, allowed: Path) -> FolderSensor:
    return FolderSensor(
        lambda: [str(allowed)],
        forbidden=lambda: [tmp_path / "system"],
        own_data=lambda: tmp_path / "spa-data",
    )


def _write(path: Path, text: str = "x", mtime_ns: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))


def test_temporary_and_lock_files_are_never_reported(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    target, predicate = {"path": str(allowed), "glob": "*"}, {"on": "added"}
    base = sensor.check(target, predicate, None, NOW)
    for name in ("a.part", "b.CRDOWNLOAD", "c.Tmp", "d.partial", "~$report.docx", "real.pdf"):
        _write(allowed / name)
    first = sensor.check(target, predicate, base.cursor, NOW)
    assert not first.changed and list(first.cursor["pending"]) == ["real.pdf"]
    second = sensor.check(target, predicate, first.cursor, NOW)
    assert second.changed and [f["rel"] for f in second.evidence["files"]] == ["real.pdf"]
    assert is_temporary("Movie.MKV.part") and is_temporary("~$Budget.xlsx")
    assert not is_temporary("part.pdf") and not is_temporary("notes~$.txt")


def test_a_file_is_reported_only_after_two_identical_checks(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    target, predicate = {"path": str(allowed), "glob": "*.pdf"}, {"on": "added"}
    base = sensor.check(target, predicate, None, NOW)
    big = allowed / "big.pdf"
    _write(big, "part one", mtime_ns=1_000_000_000_000)
    seen = sensor.check(target, predicate, base.cursor, NOW)
    assert not seen.changed  # first sight: it may still be growing
    _write(big, "part one, part two", mtime_ns=2_000_000_000_000)
    grew = sensor.check(target, predicate, seen.cursor, NOW)
    assert not grew.changed and grew.cursor["pending"]["big.pdf"][0] == len("part one, part two")
    done = sensor.check(target, predicate, grew.cursor, NOW)
    assert done.changed and done.evidence["file"] == str(big)
    assert not done.cursor["pending"]
    assert not sensor.check(target, predicate, done.cursor, NOW).changed  # told once


def test_a_pending_file_that_disappears_is_dropped(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    target = {"path": str(allowed), "glob": "*.pdf"}
    base = sensor.check(target, {}, None, NOW)
    _write(allowed / "gone.pdf")
    seen = sensor.check(target, {}, base.cursor, NOW)
    (allowed / "gone.pdf").unlink()
    after = sensor.check(target, {}, seen.cursor, NOW)
    assert not after.changed and after.cursor == {"files": {}, "pending": {}}


def test_settled_files_come_in_one_batch_with_every_name(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    target = {"path": str(allowed), "glob": "*.pdf", "recursive": True}
    base = sensor.check(target, {"on": "added"}, None, NOW)
    for rel in ("a.pdf", "b.pdf", "sub/c.pdf"):
        _write(allowed / rel)
    pending = sensor.check(target, {"on": "added"}, base.cursor, NOW)
    got = sensor.check(target, {"on": "added"}, pending.cursor, NOW)
    assert got.changed and got.evidence["count"] == 3 and got.title == "3 new files in ok"
    files = got.evidence["files"]
    assert [f["rel"] for f in files] == ["a.pdf", "b.pdf", "sub/c.pdf"]
    nested = files[2]
    assert nested["path"] == nested["file"] == str(allowed / "sub/c.pdf")
    assert nested["filename"] == nested["file_name"] == "c.pdf"
    assert len({f["fingerprint"] for f in files}) == 3
    top = got.evidence
    assert top["file"] == top["path"] == str(allowed / "a.pdf")
    assert top["name"] == top["filename"] == top["file_name"] == "a.pdf"
    assert top["rel"] == "a.pdf" and top["added"] == ["a.pdf", "b.pdf", "sub/c.pdf"]
    json.dumps(got.cursor)  # the cursor is stored as JSON


def test_a_batch_is_capped_and_the_rest_follow_next_check(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    target = {"path": str(allowed), "glob": "*.pdf"}
    base = sensor.check(target, {}, None, NOW)
    for i in range(MAX_BATCH + 5):
        _write(allowed / f"f{i:02d}.pdf")
    pending = sensor.check(target, {}, base.cursor, NOW)
    first = sensor.check(target, {}, pending.cursor, NOW)
    assert first.changed and len(first.evidence["files"]) == MAX_BATCH
    assert first.evidence["more_waiting"] == 5
    rest = sensor.check(target, {}, first.cursor, NOW)
    assert rest.changed and len(rest.evidence["files"]) == 5
    assert {f["rel"] for f in first.evidence["files"]}.isdisjoint(
        f["rel"] for f in rest.evidence["files"]
    )
    assert not sensor.check(target, {}, rest.cursor, NOW).changed


def test_changed_files_settle_too_and_an_old_cursor_keeps_working(
    tmp_path: Path, allowed: Path
) -> None:
    sensor = _folder(tmp_path, allowed)
    target = {"path": str(allowed), "glob": "*.txt"}
    _write(allowed / "notes.txt", "v1", mtime_ns=1_000_000_000_000)
    base = sensor.check(target, {"on": "changed"}, None, NOW)
    _write(allowed / "notes.txt", "v2!", mtime_ns=3_000_000_000_000)
    _write(allowed / "added.txt")  # not what an "on: changed" watch reports
    first = sensor.check(target, {"on": "changed"}, base.cursor, NOW)
    second = sensor.check(target, {"on": "changed"}, first.cursor, NOW)
    assert not first.changed and second.changed
    assert second.evidence["changed"] == ["notes.txt"] and second.evidence["added"] == []
    assert second.evidence["files"][0]["event"] == "changed"
    assert "added.txt" in second.cursor["files"]  # settled quietly
    legacy = {"files": base.cursor["files"]}  # a cursor from before the settle check
    _write(allowed / "later.txt")
    waits = sensor.check(target, {"on": "added"}, legacy, NOW)
    assert not waits.changed and "later.txt" in waits.cursor["pending"]
    assert sensor.check(target, {"on": "added"}, waits.cursor, NOW).changed


# ---- SPA's own events ----------------------------------------------------------------------------
class _Clock:
    def __init__(self, ms: int) -> None:
        self.ms = ms

    def __call__(self) -> int:
        return self.ms


def test_event_keys_are_sortable_and_only_grow_even_when_the_clock_steps_back() -> None:
    clock = _Clock(1_000)
    events = SpaEvents(clock_ms=clock)
    events.post("update_ready", "a", "A")
    first = events.last
    assert first == "0000000000001000-000000"
    events.post("update_ready", "b", "B")
    assert events.last == "0000000000001000-000001"
    clock.ms = 400  # the clock stepped back
    events.post("update_ready", "c", "C")
    assert events.last > "0000000000001000-000001"
    clock.ms = 2_000
    events.post("update_ready", "d", "D")
    assert events.last == "0000000000002000-000000"


def test_a_watch_cursor_survives_a_restart() -> None:
    before = SpaEvents(clock_ms=_Clock(1_000))
    sensor = SpaSensor(before)
    target = {"event": "update_ready"}
    before.post("update_ready", "0.9", "Old")
    base = sensor.check(target, {}, None, NOW)
    stored = json.loads(json.dumps(base.cursor))  # as the watch store keeps it
    after = SpaEvents(clock_ms=_Clock(5_000))  # SPA restarted later
    after.post("update_ready", "1.0", "SPA 1.0 is ready")
    got = SpaSensor(after).check(target, {}, stored, NOW)
    assert got.changed and got.title == "SPA 1.0 is ready" and got.cursor > stored
    assert not SpaSensor(after).check(target, {}, got.cursor, NOW).changed

    stepped = SpaEvents(clock_ms=_Clock(10))  # restarted with a clock far behind
    quiet = SpaSensor(stepped).check(target, {}, got.cursor, NOW)
    assert not quiet.changed
    stepped.post("update_ready", "1.1", "SPA 1.1 is ready")
    assert SpaSensor(stepped).check(target, {}, quiet.cursor, NOW).changed


@pytest.mark.parametrize("legacy", [7, "12", 0, {"last_seq": 3}])
def test_an_old_numeric_cursor_sees_new_events_instead_of_crashing(legacy: Any) -> None:
    events = SpaEvents()
    sensor = SpaSensor(events)
    assert cursor_key(legacy) == ""
    events.post("download_finished", "m", "Model downloaded")
    got = sensor.check({"event": "download_finished"}, {}, legacy, NOW)
    assert got.changed and got.title == "Model downloaded"
    assert cursor_key(got.cursor) == got.cursor  # migrated to the new key


@pytest.mark.parametrize("kind", TASK_EVENTS)
def test_task_events_are_accepted_with_their_metadata(kind: str) -> None:
    assert kind in SPA_EVENTS
    events = SpaEvents()
    sensor = SpaSensor(events)
    target = {"event": kind}
    sensor.validate(target, {})
    base = sensor.check(target, {}, None, NOW)
    events.post(kind, "task-1", "A task needs you", "detail", meta={"task_id": "task-1",
                "outcome": "unsure", "event": "spoofed", "nested": {"no": 1}})  # fmt: skip
    events.post("update_ready", "1.0", "Other kind")
    got = sensor.check(target, {}, base.cursor, NOW)
    assert got.changed and got.summary == "detail"
    assert got.evidence["event"] == kind and got.evidence["key"] == "task-1"
    assert got.evidence["task_id"] == "task-1" and got.evidence["outcome"] == "unsure"
    assert "nested" not in got.evidence and got.evidence["count"] == 1
    with pytest.raises(ValueError):
        events.post("task_exploded", "x", "nope")
    with pytest.raises(TargetRefused):
        sensor.validate({"event": "task_exploded"}, {})


# ---- the two-layer diff ------------------------------------------------------------------------
def test_items_are_told_apart_by_id_and_the_record_stays_bounded() -> None:
    data = {"data": {"messages": [{"messageId": "m1", "subject": "a"}, {"id": 2}]}}
    items = find_items(data)
    assert items is not None and [item_id(i) for i in items] == ["messageId:m1", "id:2"]
    assert find_items({"text": "plain", "list": [1, 2]}) is None
    new, seen = diff_items(items, None)
    assert len(new) == 2 and seen == ["messageId:m1", "id:2"]
    more = [*items, {"guid": "g3"}, {"subject": "no id"}]
    new, seen = diff_items(more, seen)
    assert [i.get("guid", i.get("subject")) for i in new] == ["g3", "no id"]
    again, seen = diff_items(more, seen)
    assert again == [] and len(seen) == 4
    many = [{"id": i} for i in range(MAX_SEEN_IDS + 100)]
    _, seen = diff_items(many, seen)
    assert len(seen) == MAX_SEEN_IDS
    repeat, _ = diff_items(many, seen)
    assert repeat == []  # every counted item stays remembered


def test_lines_are_normalized_and_the_record_stays_bounded() -> None:
    new, seen = diff_lines("one\n\n  two   words \n", None)
    assert new == ["one", "two words"] and len(seen) == 2
    new, seen = diff_lines("two\twords\nthree\none", seen)
    assert new == ["three"]
    long_text = "\n".join(f"line {i}" for i in range(MAX_SEEN_LINES + 200))
    _, seen = diff_lines(long_text, seen)
    assert len(seen) == MAX_SEEN_LINES
    assert diff_lines(long_text, seen)[0] == []


# ---- MCP watches -------------------------------------------------------------------------------
def _mcp(result: list[str], calls: list[dict[str, Any]] | None = None, risk: str = "read_only"):
    def run(args: dict[str, Any]) -> str:
        if calls is not None:
            calls.append(args)
        return result[0]

    t = tool("mail", "Recent mail", object_schema([]), risk=risk, run=run)
    t.source, t.server_identity, t.remote_name = "Mail", "stdio:mail", "mail"
    return t


def _wrapped(messages: list[dict[str, Any]]) -> str:
    return json.dumps({"text": "", "structured": {"messages": messages}, "images": []})


def test_mcp_new_items_are_seen_even_while_the_word_stays_in_older_ones() -> None:
    inbox = [{"id": "1", "subject": "Invoice March"}, {"id": "2", "subject": "Invoice April"}]
    result = [_wrapped(inbox)]
    mail = _mcp(result)
    predicate = {"contains": "invoice"}
    base = McpSensor.reading(mail, result[0], predicate, None)
    assert not base.changed and base.cursor["ids"] == ["id:1", "id:2"]
    inbox.insert(0, {"id": "3", "subject": "Invoice May"})
    result[0] = _wrapped(inbox)
    got = McpSensor.reading(mail, result[0], predicate, base.cursor)
    assert got.changed and got.evidence["count"] == 1
    assert got.evidence["items"][0]["id"] == "id:3" and "Invoice May" in got.summary
    assert "March" not in got.summary
    assert not McpSensor.reading(mail, result[0], predicate, got.cursor).changed
    inbox.insert(0, {"id": "4", "subject": "Lunch?"})
    result[0] = _wrapped(inbox)
    lunch = McpSensor.reading(mail, result[0], predicate, got.cursor)
    assert not lunch.changed  # new, but not what the watch looks for
    inbox.insert(0, {"id": "5", "subject": "Invoice June"})
    result[0] = json.dumps({"messages": inbox})  # plain JSON text works as well
    june = McpSensor.reading(mail, result[0], predicate, lunch.cursor)
    assert june.changed and june.evidence["items"][0]["id"] == "id:5"


def test_mcp_field_match_and_structured_arguments() -> None:
    inbox = [{"uid": 1, "from": "boss@work.example", "subject": "Hi"}]
    result = [json.dumps(inbox)]
    mail = _mcp(result)
    sensor = McpSensor(lambda name: mail)
    target = {"tool": mail.permission_key, "args": {"folder": "inbox"}}
    predicate = {"contains": "boss", "field": "from"}
    assert sensor.candidate(target) == (mail, {"folder": "inbox"})
    base = McpSensor.reading(mail, result[0], predicate, None)
    inbox.append({"uid": 2, "from": "friend@home.example", "subject": "about my boss"})
    result[0] = json.dumps(inbox)
    assert not McpSensor.reading(mail, result[0], predicate, base.cursor).changed
    inbox.append({"uid": 3, "from": "boss@work.example", "subject": "Meeting"})
    result[0] = json.dumps(inbox)
    fresh = McpSensor.reading(mail, result[0], predicate, base.cursor)
    assert fresh.changed and fresh.evidence["items"][0]["id"] == "uid:3"
    assert sensor.egress(target)["arguments"] == {"folder": "inbox"}  # type: ignore[index]
    assert McpSensor._call(mail.permission_key) == (mail.permission_key, {})


def test_mcp_plain_text_falls_back_to_new_lines_and_rules_stay() -> None:
    result = ["Order 1 shipped\nOrder 2 shipped"]
    feed = _mcp(result)
    predicate = {"contains": "shipped"}
    base = McpSensor.reading(feed, result[0], predicate, None)
    assert not base.changed and len(base.cursor["lines"]) == 2
    result[0] = "Order 3 shipped\nOrder 1   shipped\nOrder 2 shipped"
    got = McpSensor.reading(feed, result[0], predicate, base.cursor)
    assert got.changed and got.evidence["lines"] == ["Order 3 shipped"]
    result[0] = "\n".join(f"entry {i}" for i in range(MAX_SEEN_LINES + 50))
    big = McpSensor.reading(feed, result[0], {}, got.cursor)
    assert len(big.cursor["lines"]) <= MAX_SEEN_LINES
    result[0] = json.dumps({"rows": [{"id": i} for i in range(MAX_SEEN_IDS + 50)]})
    items = McpSensor.reading(feed, result[0], {}, big.cursor)
    assert not items.changed  # the result's shape changed: a new baseline for items
    assert len(items.cursor["ids"]) == MAX_SEEN_IDS
    writer = _mcp(result, risk="reversible")
    with pytest.raises(TargetRefused, match="foreground only"):
        McpSensor(lambda name: writer).validate({"tool": feed.permission_key}, {})


# ---- page watches ------------------------------------------------------------------------------
def _page(body: list[bytes]) -> PageSensor:
    def fetch(url: str, headers: dict[str, str], limit: int) -> Fetched:
        return Fetched(200, {"content-type": "text/html; charset=utf-8"}, body[0])

    return PageSensor(fetch=fetch, url_rule=lambda url: None)


TARGET = {"url": "https://news.example/list"}


def test_page_reports_only_the_lines_added() -> None:
    body = [b"<ul><li>Story A</li><li>Story B</li></ul>"]
    sensor = _page(body)
    base = sensor.check(TARGET, {}, None, NOW)
    assert not base.changed
    body[0] = b"<ul><li>Story C</li><li>Story A</li><li>Story B</li></ul>"
    got = sensor.check(TARGET, {}, base.cursor, NOW)
    assert got.changed and got.evidence["added"] == ["Story C"]
    assert "Story A" not in got.summary
    body[0] = b"<ul><li>Story C</li><li>Story A</li></ul>"  # only a removal
    assert not sensor.check(TARGET, {}, got.cursor, NOW).changed
    assert page_text(b"<p>a</p><p>b</p>", "text/html") == "a b"
    assert page_lines(b"<p>a <b>b</b></p><div>c</div>", "text/html") == ["a b", "c"]


def test_page_anchor_narrows_the_watched_region_and_noise_can_be_ignored() -> None:
    def html(releases: str, footer: str) -> bytes:
        return (
            f"<h1>Site</h1><h2>Releases</h2><p>{releases}</p><h2>Footer</h2><p>{footer}</p>"
        ).encode()

    body = [html("v1.0", "visitors 10")]
    sensor = _page(body)
    predicate = {"anchor": "Releases", "anchor_end": "Footer"}
    sensor.validate(TARGET, predicate)
    base = sensor.check(TARGET, predicate, None, NOW)
    body[0] = html("v1.0", "visitors 11")
    outside = sensor.check(TARGET, predicate, base.cursor, NOW)
    assert not outside.changed
    body[0] = html("v1.1 v1.0", "visitors 12")
    inside = sensor.check(TARGET, predicate, outside.cursor, NOW)
    assert inside.changed and inside.evidence["added"] == ["v1.1 v1.0"]
    body[0] = b"<p>Nothing here</p>"
    with pytest.raises(SensorError, match="not on the page"):
        sensor.check(TARGET, predicate, inside.cursor, NOW)

    noisy = [b"<p>Status: open</p><p>Updated 12:30, 2026-12-11</p>"]
    calm = _page(noisy)
    quiet = {"ignore_noise": True}
    first = calm.check(TARGET, quiet, None, NOW)
    noisy[0] = b"<p>Status: open</p><p>Updated 12:31, 2026-12-11</p>"
    assert not calm.check(TARGET, quiet, first.cursor, NOW).changed
    plain = calm.check(TARGET, {}, None, NOW)
    noisy[0] = b"<p>Status: open</p><p>Updated 12:32, 2026-12-11</p>"
    assert calm.check(TARGET, {}, plain.cursor, NOW).changed  # without the option, it counts
    assert strip_noise("Posted 5 minutes ago at 10:15 pm") == "Posted at"


@pytest.mark.parametrize(
    "shell",
    [
        b'<html><body><div id="root"></div><script src="/app.js"></script></body></html>',
        b"<html><body><noscript>Please enable JavaScript to use this site.</noscript>"
        b"<script>boot()</script></body></html>",
        b"<html><body><script>render()</script></body></html>",
    ],
)
def test_a_javascript_shell_is_said_plainly_instead_of_flapping(shell: bytes) -> None:
    sensor = _page([shell])
    with pytest.raises(SensorError, match="JavaScript"):
        sensor.check(TARGET, {}, None, NOW)
    with pytest.raises(SensorError, match="JavaScript"):
        sensor.check(TARGET, {}, {"fingerprint": "old", "lines": []}, NOW)


def test_page_text_that_comes_back_is_news_again_and_old_cursors_rebaseline() -> None:
    body = [b"<p>Widget</p><p>Out of stock</p>"]
    sensor = _page(body)
    predicate = {"contains": "in stock"}
    cursor = sensor.check(TARGET, predicate, None, NOW).cursor
    results = []
    for state in (b"In stock", b"Out of stock", b"In stock", b"In stock"):
        body[0] = b"<p>Widget</p><p>" + state + b"</p>"
        got = sensor.check(TARGET, predicate, cursor, NOW)
        results.append(got.changed)
        cursor = got.cursor
    assert results == [True, False, True, False]
    legacy = {"fingerprint": "from-before", "found": False}
    assert not sensor.check(TARGET, predicate, legacy, NOW).changed


def test_page_rejects_overlong_anchor() -> None:
    with pytest.raises(TargetRefused):
        _page([b""]).validate(TARGET, {"anchor": "x" * 201})


# ---- reflexes ----------------------------------------------------------------------------------
def _learn(
    tmp_path: Path, allowed: Path, initiator: str
) -> tuple[ReflexCompiler, dict[str, Any] | None]:
    memory = Memory(tmp_path / "m.db")
    tools: dict[str, Tool] = {t.name: t for t in builtin_tools(memory, lambda: [str(allowed)])}
    compiler = ReflexCompiler(
        tmp_path / f"reflexes-{initiator}.json",
        enabled_skills=lambda: ["lister"],
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    wrapped = {t.name: t for t in compiler.recorder.wrap([tools["list_files"]])}
    compiled = None
    for i in range(3):
        folder = allowed / f"{initiator}{i}"
        folder.mkdir()
        compiler.task_starting()
        wrapped["list_files"].run({"path": str(folder)})
        run = TaskRun(
            f"t{i}", f"show what is in {folder} now", f"k{i}",
            deadline=time.monotonic() + 60, record_change=lambda k, c: None,
            initiator=initiator,
        )  # fmt: skip
        run.completed = True
        run.skills_used = ["lister"]
        compiled = compiler.observe(run)
    return compiler, compiled


def test_reflexes_learn_from_summoned_tasks(tmp_path: Path, allowed: Path) -> None:
    _, compiled = _learn(tmp_path, allowed, "summon")
    assert compiled is not None and compiled["skill"] == "lister"


@pytest.mark.parametrize("initiator", ["watch", "proactive", "unknown"])
def test_reflexes_never_learn_from_watch_runs(
    tmp_path: Path, allowed: Path, initiator: str
) -> None:
    compiler, compiled = _learn(tmp_path, allowed, initiator)
    assert compiled is None and compiler.list() == []


def test_reflexes_never_learn_from_tainted_summon_runs(tmp_path: Path, allowed: Path) -> None:
    memory = Memory(tmp_path / "m.db")
    tools: dict[str, Tool] = {t.name: t for t in builtin_tools(memory, lambda: [str(allowed)])}
    path = tmp_path / "reflexes-tainted.json"
    compiler = ReflexCompiler(
        path,
        enabled_skills=lambda: ["lister"],
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    wrapped = {t.name: t for t in compiler.recorder.wrap([tools["list_files"]])}
    for i in range(3):
        folder = allowed / f"s{i}"
        folder.mkdir()
        compiler.task_starting()
        wrapped["list_files"].run({"path": str(folder)})
        run = TaskRun(
            f"t{i}", f"show what is in {folder} now", f"k{i}",
            deadline=time.monotonic() + 60, record_change=lambda k, c: None,
            initiator="summon",
        )  # fmt: skip
        run.completed = True
        run.tainted_at_end = True
        run.skills_used = ["lister"]
        assert compiler.observe(run) is None
    assert not path.exists()


def test_mcp_sensor_blocks_cua_tools_and_validates_schema() -> None:
    cua_tool = tool(
        "read_window",
        "Read desktop window",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        risk="read_only",
        run=lambda args: "{}",
        source="computer",
        side_effects=("screen",),
    )
    with pytest.raises(TargetRefused):
        McpSensor(lambda name: cua_tool).validate({"tool": "read_window", "args": {"id": "1"}}, {})

    local_tool = tool(
        "list_items",
        "List items",
        {"type": "object", "properties": {"folder": {"type": "string"}}, "required": ["folder"]},
        risk="read_only",
        run=lambda args: '{"items": []}',
        source="mail",
        server_identity="stdio:mail",
        remote_name="list_items",
    )
    with pytest.raises(TargetRefused):
        McpSensor(lambda name: local_tool).validate({"tool": "list_items", "args": {}}, {})


def test_mcp_empty_feed_establishes_item_baseline() -> None:
    payloads = [
        json.dumps({"items": []}),
        json.dumps({"items": [{"id": "m1", "subject": "Urgent invoice"}]}),
    ]
    mcp_tool = tool(
        "list_mail",
        "List mail",
        {"type": "object"},
        risk="read_only",
        run=lambda args: payloads.pop(0),
        source="mail",
        server_identity="stdio:mail",
        remote_name="list_mail",
    )
    first = McpSensor.reading(mcp_tool, payloads[0], {"contains": "invoice"}, None)
    assert not first.changed and first.cursor["ids"] == []
    second = McpSensor.reading(mcp_tool, payloads[1], {"contains": "invoice"}, first.cursor)
    assert second.changed and second.evidence["item_id"] == "id:m1"


def test_folder_sensor_rejects_unc_and_skips_secret_files(tmp_path: Path, allowed: Path) -> None:
    sensor = _folder(tmp_path, allowed)
    with pytest.raises(TargetRefused):
        sensor.validate({"path": r"\\server\share\docs"}, {})
    (allowed / "id_rsa").write_text("SECRET=1", encoding="utf-8")
    (allowed / "report.txt").write_text("ok", encoding="utf-8")
    snap = sensor.snapshot({"path": str(allowed), "glob": "*"})
    assert "id_rsa" not in snap and "report.txt" in snap


def test_page_sensor_static_noscript_single_line_anchor_and_rearming() -> None:
    # A short static HTML page with an innocent <noscript> is not a JS shell.
    html_a = b"<html><body><p>Start: In stock :End</p><noscript>Plain HTML</noscript></body></html>"
    html_b = b"<html><body><p>Start: Sold out :End</p><noscript>Plain HTML</noscript></body></html>"
    body = [html_b]
    sensor = _page(body)
    pred = {"anchor": "Start:", "anchor_end": ":End", "contains": "In stock"}
    c0 = sensor.check(TARGET, pred, None, NOW)
    assert not c0.changed
    body[0] = html_a
    c1 = sensor.check(TARGET, pred, c0.cursor, NOW)
    assert c1.changed
    body[0] = html_b
    c2 = sensor.check(TARGET, pred, c1.cursor, NOW)
    assert not c2.changed
    body[0] = html_a
    c3 = sensor.check(TARGET, pred, c2.cursor, NOW)
    assert c3.changed and c3.fingerprint != c1.fingerprint
