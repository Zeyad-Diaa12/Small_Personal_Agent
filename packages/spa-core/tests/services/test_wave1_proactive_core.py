"""Wave 1A regressions through the application and local watch store. Offline."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.proactive import fill_from_evidence
from spa_core.api.server import RpcError
from spa_core.app import Application
from spa_core.integrations.win32_system import FocusState, PowerStatus
from spa_core.runtime.lifecycle import P0_INTERACTIVE
from spa_core.services.sensors import Reading
from spa_core.services.watch_service import WatchService
from spa_core.storage.watches import WatchStore
from spa_model import ModelResponse, ScriptedBackend

NOW = datetime(2026, 12, 11, tzinfo=UTC)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


@pytest.fixture
def app(tmp_path: Path, work: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Application]:
    data = tmp_path / "data"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    app = Application(data)
    app.settings.proactivity_level = "act"
    app.settings.allowed_folders = [str(work)]
    app.settings.quiet_hours_enabled = False
    try:
        yield app
    finally:
        app.watches.stop()
        app.watch_store.close()
        app.memory.close()


@pytest.mark.parametrize(
    ("slot", "value"),
    [
        ("filename", "some/where"),
        ("name", r"some\where"),
        ("file", ".."),
        ("filename", "c:report"),
        ("name", "report\x00"),
        ("name", "line\nname"),
        ("file", "NUL.txt"),
        ("filename", "report..txt"),
        ("rel", "../report"),
        ("rel", "/report"),
        ("rel", r"C:\report"),
        ("rel", r"sub\..\file"),
        ("item_id", "a" * 129),
        ("item_id", "a/b"),
        ("date", "2026-02-30"),
        ("date", "2026-01-01-attack"),
        ("path", "relative/file"),
        ("path_in_allowed_folder", r"\rooted"),
        ("untyped", "harmless"),
        ("raw:untyped", "harmless"),
    ],
)
def test_unsafe_evidence_is_rejected(slot: str, value: str, work: Path) -> None:
    with pytest.raises(ValueError):
        fill_from_evidence("{" + slot + "}", {slot: value}, [str(work)])


def test_typed_evidence_accepts_valid_values_and_checks_containment(work: Path) -> None:
    evidence = {
        "filename": "a.pdf", "rel": "nested/a.pdf", "suffix": "safe-id:3",
        "date": "2026-12-11T12:30:00Z", "file": str(work / "a.pdf"),
    }  # fmt: skip
    assert fill_from_evidence(
        ["{file}", "{rel}", "{item_id:suffix}", "{date}", "{path}"], evidence, [str(work)]
    ) == ["a.pdf", "nested/a.pdf", "safe-id:3", evidence["date"], evidence["file"]]
    for invalid in (work.parent / "elsewhere", work / ".." / "elsewhere"):
        with pytest.raises(ValueError):
            fill_from_evidence("{path}", {"path": str(invalid)}, [str(work)])
    with pytest.raises(ValueError):
        fill_from_evidence("{path}/../escape", {"path": str(work)}, [str(work)])


def _watch(app: Application, work: Path, steps: list[dict[str, Any]]) -> dict[str, Any]:
    return app.watches.create(
        {
            "kind": "folder", "target": str(work), "level": "suggest",
            "condition": "*.pdf", "instruction": "Make a local note",
            "predicate": {"routine": steps},
        }
    )  # fmt: skip


def _write(path: Path) -> dict[str, Any]:
    return {"tool": "write_file", "args": {"path": str(path), "content": "seen"}}


def _approve(app: Application, watch: dict[str, Any]) -> dict[str, Any]:
    params = {"watch_id": watch["id"], "level": "act"}
    preview = app.approve_proposal(params)["rehearsal"]
    assert preview["approvable"], preview["problems"]
    return app.approve_proposal(
        {**params, "confirm": True, "revision": preview["revision"],
         "dry_run_hash": preview["dry_run_hash"]}
    )["watch"]  # fmt: skip


def test_approval_binds_the_displayed_dry_run_and_running_routine(
    app: Application, work: Path
) -> None:
    original, tampered = work / "approved.txt", work / "tampered.txt"
    watch = _watch(app, work, [_write(original)])
    assert watch["predicate"]["glob"] == "*.pdf" and watch["target"]["glob"] == "*.pdf"
    assert watch["instruction"] == "Make a local note"
    params = {"watch_id": watch["id"], "level": "act"}
    rpc = app.server._handlers["proactive.approve_proposal"]
    with pytest.raises(RpcError, match="rehearsal"):
        rpc({**params, "confirm": True})
    rehearsal = rpc(params)["rehearsal"]
    assert rpc(params)["rehearsal"]["dry_run_hash"] == rehearsal["dry_run_hash"]
    with pytest.raises(RpcError, match="dry run changed"):
        rpc({**params, "confirm": True, "revision": watch["revision"], "dry_run_hash": "wrong"})
    active = rpc({
        **params, "confirm": True, "revision": watch["revision"],
        "dry_run_hash": rehearsal["dry_run_hash"],
    })["watch"]  # fmt: skip
    assert active["approved_revision"] == active["revision"]
    assert active["approved_dry_run_hash"] == rehearsal["dry_run_hash"]
    item = app.watch_store.commit_check(
        active["id"], active["revision"], state={},
        item={"fingerprint": "change", "title": "New file", "summary": "New file",
              "source_label": "Folder work"},
    )  # fmt: skip
    assert item is not None
    forged = {**active, "predicate": {"routine": [_write(tampered)]}}
    assert not app.proactive.act(forged, item)["ran"] and not tampered.exists()
    assert app.proactive.act(active, item)["ok"] and original.exists()
    assert not app.proactive.act(active, item)["ran"]
    app.watches.update(active["id"], {"interval_s": 900})
    assert not app.proactive.act(active, item)["ran"]


class Changes:
    kind = "folder"

    def __init__(self, files: list[dict[str, Any]] | None = None) -> None:
        self.files = files

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        pass

    def egress(self, target: dict[str, Any]) -> None:
        return None

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        return Reading(
            changed=True, cursor=now.isoformat(), fingerprint=now.isoformat(),
            title="A change", summary="Plain summary", source_label="Folder",
            evidence={"files": self.files} if self.files is not None else {},
        )  # fmt: skip


def _service(app: Application, sensor: Changes, **kwargs: Any) -> WatchService:
    return WatchService(
        app.watch_store,
        settings=lambda: app.settings,
        audit=app.audit,
        sensors={"folder": sensor, "mcp": sensor, "spa": sensor},
        power=PowerStatus,
        focus=FocusState,
        clock=kwargs.pop("clock", lambda: NOW),
        **kwargs,
    )


def test_busy_batch_triggers_survive_reopening_and_drain_once(
    app: Application, work: Path, tmp_path: Path
) -> None:
    watch = _approve(app, _watch(app, work, [_write(work / "fixed.txt")]))
    busy = True
    seen: list[str] = []
    files = [{"filename": f"{i}.pdf", "rel": f"{i}.pdf"} for i in range(23)]

    def on_item(w: dict[str, Any], item: dict[str, Any]) -> None:
        assert w["id"] == watch["id"]
        seen.append(item["evidence"]["filename"])

    service = _service(
        app,
        Changes(files),
        emit=lambda *_: None,
        agent_busy=lambda: busy,
        on_item=on_item,
    )
    assert service.tick() == 1 and seen == []
    reopened = WatchStore(tmp_path / "data" / "watches.db")
    try:
        assert len(reopened.pending_act(23)) == 20
        busy = False
        assert service.tick() == 0
        assert seen == [f"{i}.pdf" for i in range(20)]
        assert service.tick() == 0
        assert len(seen) == 20 and reopened.pending_act(23) == []
    finally:
        reopened.close()


def test_partial_act_leaves_an_unread_undoable_report(
    app: Application, work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = work / "first.txt", work / "second.txt"
    watch = _approve(app, _watch(app, work, [_write(first), _write(second)]))
    # Simulate a user task arriving after the first tool commits its file.
    monkeypatch.setattr(app.proactive, "_agent_busy", first.exists)
    service = _service(app, Changes(), emit=lambda *_: None, on_item=app.proactive.act)
    service.tick()
    assert first.exists() and not second.exists()
    report = app.watches.inbox("unread")["items"][0]
    assert report["title"].endswith("stopped midway") and report["watch_id"] == watch["id"]
    assert report["evidence"]["changes"][0]["path"] == str(first)
    result = app.task_undo.undo(report["undo_key"], report["chat_id"])
    assert result["undone"] == 1 and not first.exists()
    service.tick()
    assert not first.exists()


def test_slow_delivery_releases_poll_lock(app: Application, work: Path) -> None:
    entered, release = threading.Event(), threading.Event()

    def slow(*args: Any) -> None:
        entered.set()
        assert release.wait(5)

    _approve(app, _watch(app, work, [_write(work / "fixed.txt")]))
    service = _service(app, Changes(), emit=lambda *_: None, on_item=slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(service.tick)
        try:
            assert entered.wait(3)
            assert pool.submit(service.tick).result(2) == 0
        finally:
            release.set()
        assert first.result(3) == 1


def test_scheduler_keeps_polling_while_the_delivery_worker_runs(
    app: Application, work: Path
) -> None:
    entered, release, polled_again = threading.Event(), threading.Event(), threading.Event()
    ticks = count()
    _watch(app, work, [])

    class Sensor(Changes):
        def check(
            self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
        ) -> Reading:
            if cursor is not None and entered.is_set():
                polled_again.set()
            return super().check(target, predicate, cursor, now)

    def emit(method: str, params: dict[str, Any]) -> None:
        if method == "notice.created":
            entered.set()
            assert release.wait(5)

    service = _service(
        app, Sensor(), emit=emit, tick_s=0.05,
        clock=lambda: NOW + timedelta(minutes=10 * next(ticks)),
    )  # fmt: skip
    assert service.start()
    try:
        assert entered.wait(3) and polled_again.wait(3)
    finally:
        release.set()
        service.stop()


def test_user_lease_aborts_digest_and_gets_the_slot(
    app: Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    generating, aborted = threading.Event(), threading.Event()

    class Backend(ScriptedBackend):
        def abort(self) -> None:
            aborted.set()

    def reply(*args: Any) -> ModelResponse:
        generating.set()
        assert aborted.wait(5)
        return ModelResponse.of_text("Preempted text")

    backend = Backend(reply)
    monkeypatch.setattr(app.proactive, "_backend", lambda: backend)
    monkeypatch.setattr(app.proactive, "_local_ready", lambda: True)
    monkeypatch.setattr(app.proactive, "_on_battery", lambda: False)
    monkeypatch.setattr(app.arbiter, "_is_ready", lambda: True)
    monkeypatch.setattr(app.arbiter, "_warm_up", lambda *_: True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(app.proactive.digest, {"file": "a.pdf"})
        assert generating.wait(3)
        with app.arbiter.acquire(P0_INTERACTIVE, timeout_s=2) as lease:
            assert lease is not None and aborted.is_set()
        assert result.result(3) is None


@pytest.mark.parametrize("kind", ["mcp", "spa", "time"])
def test_monotonic_feeds_keep_delivering_at_notice_level(app: Application, kind: str) -> None:
    events = []
    service = _service(app, Changes(), emit=lambda method, params: events.append((method, params)))
    service._sensors[kind] = Changes()
    watch = service.create({"kind": kind, "target": {}, "level": "notice"})
    for step in range(8):
        service.tick(NOW + timedelta(hours=step))
    notices = [p for m, p in events if m == "notice.created"]
    # "Inbox only" is silent for every kind, reminders included (ADR-0065).
    assert len(notices) == 8 and not any(p["interrupt"] for p in notices)
    assert service.describe(service.get(watch["id"]))["paused_reason"] is None


def test_selection_goes_to_the_agent_with_its_original_attachment(
    app: Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    attachments = [{"kind": "selection", "text": "selected text", "source": "Editor"}]
    seen: list[tuple[str, Any]] = []
    monkeypatch.setattr(app.agent, "submit", lambda text, data: seen.append((text, data)))
    app.server._handlers["instruction.submit"]({"text": "/sleep", "attachments": attachments})
    assert seen == [("/sleep", attachments)]


def test_task_events_reach_the_spa_feed(app: Application, monkeypatch: pytest.MonkeyPatch) -> None:
    from spa_core.services.sensors import spa_sensor

    scenarios = [
        ("task.completed", {"outcome": "unsure"}, "task_unsure"),
        ("task.cancelled", {}, "task_stopped"),
        ("agent.thinking", {"step": "last"}, "task_stopped"),
        ("task.failed", {}, "task_failed"),
        ("task.waiting", {}, "task_waiting"),
        ("approval.requested", {}, "task_waiting"),
    ]
    # Exercise the composition root with the Wave 1B sensor's event kinds.
    monkeypatch.setattr(spa_sensor, "SPA_EVENTS", tuple({kind for _, _, kind in scenarios}))
    for i, (method, params, kind) in enumerate(scenarios):
        watch = app.watches.create({"kind": "spa", "target": kind})
        start = NOW + timedelta(minutes=2 * i)
        app.watches.tick(start)
        app._agent_event(method, {"task_id": f"task-{i}", **params})
        app.watches.tick(start + timedelta(minutes=1))
        notices = app.watch_store.list_inbox(watch_id=watch["id"])
        assert len(notices) == 1 and notices[0]["evidence"]["event"] == kind
