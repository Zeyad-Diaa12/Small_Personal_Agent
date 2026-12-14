"""The companion's methods for watches, the inbox, resources, settings.patch, undo and reflexes,
through the real application (ADR-0058, ADR-0060, ADR-0061). No model, no network."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import RpcError
from spa_core.tools.changes import Journal, recording, writing


class FakeServer:
    def __init__(self) -> None:
        self.methods: dict[str, Any] = {}

    def handle(self, name: str, fn: Any) -> None:
        self.methods[name] = fn

    def __call__(self, name: str, params: dict[str, Any] | None = None) -> Any:
        return self.methods[name](params or {})


class NoModel:
    """A backend that fails the test if anything asks the model."""

    def info(self) -> Any:
        raise AssertionError("the model was asked")

    def generate(self, *args: Any) -> Any:
        raise AssertionError("the model was asked")


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    application = Application(tmp_path / "data")
    cast(Any, application.agent)._backend = lambda: NoModel()
    emitted: list[tuple[str, dict[str, Any]]] = []
    application.server.emit = lambda m, p: emitted.append((m, p))  # type: ignore[method-assign]
    application.emitted = emitted  # type: ignore[attr-defined]
    try:
        yield application
    finally:
        application.watches.stop()
        application.memory.close()
        application.watch_store.close()


@pytest.fixture
def rpc(app: Any) -> FakeServer:
    server = FakeServer()
    RpcHandlers(app).register(server)  # type: ignore[arg-type]
    return server


@pytest.fixture
def allowed(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


def test_every_frozen_method_is_registered(rpc: FakeServer) -> None:
    frozen = {
        "settings.patch", "runtime.resources", "model.warm", "tasks.undoable", "task.undo",
        "tasks.undo", "watches.list", "watches.create", "watches.update", "watches.delete",
        "watches.test", "watches.set_paused", "proactive.inbox", "proactive.open",
        "proactive.snooze", "proactive.dismiss", "proactive.approve_proposal", "egress.summary",
        "reflex.list",
        "watches.mcp_tools", "watches.mcp_grants", "watches.grant_mcp_read",
        "watches.revoke_mcp_grant", "proactive.summarize",
    }  # fmt: skip
    assert frozen <= set(rpc.methods)


def test_settings_patch_changes_only_what_it_names(app: Any, rpc: FakeServer) -> None:
    before = app.settings.to_dict()
    result = rpc(
        "settings.patch", {"patch": {"quiet_hours_start": "23:00", "model": {"max_tokens": 777}}}
    )
    assert set(result) == {"revision", "settings", "previous_revision"}
    assert result["previous_revision"] != result["revision"]
    after = result["settings"]
    assert after["quiet_hours_start"] == "23:00" and after["model"]["max_tokens"] == 777
    assert after["model"]["alias"] == before["model"]["alias"]
    assert after["approval_mode"] == before["approval_mode"]
    assert after["allowed_folders"] == before["allowed_folders"]
    with pytest.raises(RpcError):
        rpc("settings.patch", {"patch": {"no_such_setting": 1}})
    with pytest.raises(RpcError):
        rpc("settings.patch", {"patch": {"model": {"nope": 1}}})
    with pytest.raises(RpcError):
        rpc("settings.patch", {"patch": {"max_steps": "many"}})
    with pytest.raises(RpcError) as stale:
        rpc("settings.patch", {"patch": {"routing": True}, "revision": "old"})
    assert stale.value.code == -32001


def test_settings_patch_reveals_a_change_made_elsewhere(app: Any, rpc: FakeServer) -> None:
    # A Settings page loads, then the chat header switches the approval mode.
    loaded = rpc("settings.snapshot")["revision"]
    other = "auto" if app.settings.approval_mode != "auto" else "manual"
    rpc("approvals.set_mode", {"mode": other})
    patched = rpc("settings.patch", {"patch": {"quiet_hours_start": "22:00"}})
    # The page can tell its revision is not the one the patch applied to: a conflict.
    assert patched["previous_revision"] != loaded


def test_resources_and_warm_answer_at_once(rpc: FakeServer) -> None:
    resources = rpc("runtime.resources")
    assert set(resources) >= {
        "core_mb", "llama_mb", "total_mb", "vram_used_mb", "vram_total_mb", "model_state",
        "standby_reason",
    }  # fmt: skip
    assert resources["model_state"] == "stopped" and resources["standby_reason"] is None
    assert rpc("model.warm") == {"state": "stopped"}


def test_undoable_tasks_and_undo_with_a_chat_id(app: Any, rpc: FakeServer, tmp_path: Path) -> None:
    chat = app.chats.create_proactive_chat("Watch", "Folder", "A file changed")
    target = tmp_path / "notes.txt"
    target.write_text("original", encoding="utf-8")
    journal = Journal(lambda change: app.chats.record_change("key1", change.to_dict(), chat))
    with recording(journal), writing(target):
        target.write_text("changed", encoding="utf-8")
    listed = rpc("tasks.undoable", {"chat_id": chat, "limit": 5})["tasks"]
    assert [t["undo_key"] for t in listed] == ["key1"]
    result = rpc("task.undo", {"undo_key": "key1", "chat_id": chat})
    assert result["undone"] == 1 and result["chat_id"] == chat
    assert target.read_text(encoding="utf-8") == "original"
    assert rpc("tasks.undoable", {"chat_id": chat})["tasks"] == []


def test_watch_lifecycle_inbox_and_open(app: Any, rpc: FakeServer, allowed: Path) -> None:
    patch = {
        "allowed_folders": [str(allowed)],
        "proactivity_level": "notice",
        "quiet_hours_enabled": False,
    }
    rpc("settings.patch", {"patch": patch})
    target = {"path": str(allowed), "glob": "*.pdf"}
    created = rpc("watches.create", {"name": "Work", "kind": "folder", "target": target})["watch"]
    assert created["status"] == "active" and created["level"] == "notice"
    assert ("watch.status", {"watch_id": created["id"], "status": "active"}) in app.emitted
    assert [w["id"] for w in rpc("watches.list")["watches"]] == [created["id"]]
    tested = rpc("watches.test", {"watch_id": created["id"]})
    assert tested["ok"] and tested["egress"] is None  # a folder watch stays on this computer

    assert app.watches.tick() == 1  # baseline
    (allowed / "invoice.pdf").write_text("x", encoding="utf-8")
    app.emitted.clear()
    from datetime import UTC, datetime

    base = datetime.now(UTC) + timedelta(minutes=10)
    app.watches.tick(base)  # first sight waits one more check to settle
    assert app.emitted == []
    app.watches.tick(base + timedelta(minutes=5))
    assert [m for m, _ in app.emitted] == ["notice.created", "inbox.changed"]
    inbox = rpc("proactive.inbox")
    assert inbox["unread_count"] == 1 and inbox["items"][0]["title"].startswith("1 new file")
    opened = rpc("proactive.open", {"item_id": inbox["items"][0]["id"]})
    assert opened["opened"] and app.chats.active == opened["chat_id"]
    assert rpc("proactive.inbox")["unread_count"] == 0

    updated = rpc("watches.update", {"watch_id": created["id"], "name": "Invoices"})["watch"]
    assert updated["name"] == "Invoices"
    paused = rpc("watches.set_paused", {"watch_id": created["id"], "paused": True})["watch"]
    assert paused["status"] == "paused"
    with pytest.raises(RpcError):
        rpc("watches.create", {"kind": "folder", "target": {"path": str(allowed / ".ssh")}})
    with pytest.raises(RpcError):
        rpc("proactive.snooze", {"item_id": inbox["items"][0]["id"], "minutes": 0})
    assert rpc("proactive.dismiss", {"item_id": "missing"}) == {"dismissed": False}
    assert rpc("watches.delete", {"watch_id": created["id"]}) == {"deleted": True}
    assert rpc("watches.list")["watches"] == []


def test_proposals_from_repeated_checks_and_their_approval(
    app: Any, rpc: FakeServer, allowed: Path
) -> None:
    rpc(
        "settings.patch",
        {"patch": {"allowed_folders": [str(allowed)], "proactivity_level": "notice"}},
    )
    target = str(allowed)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    app.watch_store.record_routine_use("list_files", target, yesterday)
    app.watch_store.record_routine_use("list_files", target, yesterday)
    app._on_routine_candidate("list_files", target)  # the third check, on a second day
    proposals = rpc("proactive.inbox")["proposals"]
    assert len(proposals) == 1 and proposals[0]["status"] == "proposed"
    assert app.watches.tick() == 0  # a proposal never runs
    approved = rpc("proactive.approve_proposal", {"watch_id": proposals[0]["id"]})
    assert approved["approved"] and approved["watch"]["status"] == "active"


def test_act_needs_a_rehearsal_the_user_confirms(app: Any, rpc: FakeServer, allowed: Path) -> None:
    rpc(
        "settings.patch", {"patch": {"allowed_folders": [str(allowed)], "proactivity_level": "act"}}
    )
    routine = [{"tool": "write_file", "args": {"path": str(allowed / "seen.txt"), "content": "x"}}]
    watch = rpc("watches.create", {"kind": "folder", "target": {"path": str(allowed)},
                                   "predicate": {"on": "added", "routine": routine},
                                   "level": "suggest", "name": "W"})["watch"]  # fmt: skip
    shown = rpc("proactive.approve_proposal", {"watch_id": watch["id"], "level": "act"})
    assert shown["approved"] is False and shown["rehearsal"]["approvable"], shown
    with pytest.raises(RpcError):
        rpc(
            "proactive.approve_proposal",
            {"watch_id": watch["id"], "level": "act", "confirm": True, "revision": 999},
        )
    done = rpc("proactive.approve_proposal",
               {"watch_id": watch["id"], "level": "act", "confirm": True,
                "revision": watch["revision"],
                "dry_run_hash": shown["rehearsal"]["dry_run_hash"]})  # fmt: skip
    assert done["approved"] and done["watch"]["level"] == "act"
    assert not (allowed / "seen.txt").exists()  # approving runs nothing


def test_egress_summary_and_reflex_list(app: Any, rpc: FakeServer) -> None:
    summary = rpc("egress.summary")
    assert set(summary) == {"cloud", "page_watches", "remote_mcp", "browser", "updates"}
    assert summary["cloud"]["on"] is False and summary["page_watches"] == []
    assert rpc("reflex.list") == {"reflexes": []}


def test_kill_switch_pauses_watches_and_slash_commands_skip_the_model(
    app: Any, rpc: FakeServer
) -> None:
    rpc("agent.stop")
    assert app.agent.stopped and app.watches.halted
    rpc("agent.resume")
    resumed = rpc("instruction.submit", {"text": "/watches resume"})
    assert resumed["fast_path"] == "slash" and resumed["result"] == {
        "halted": False, "message": "Watches are running again.",
    }  # fmt: skip
    assert not app.watches.halted
    paused = rpc("instruction.submit", {"text": "/watches pause"})
    assert paused["task_id"] is None and app.watches.halted
    slept = rpc("instruction.submit", {"text": "/sleep"})
    # Nothing was parked, and the reply says so instead of a bare "Done."
    assert slept["result"] == {
        "parked": False, "state": "stopped", "message": "No local model is running.",
    }  # fmt: skip
    nothing = rpc("instruction.submit", {"text": "/undo"})
    assert "error" in nothing and not app.agent.busy


def test_the_kill_switch_pause_ends_through_watches_set_paused(
    app: Any, rpc: FakeServer, allowed: Path
) -> None:
    rpc(
        "settings.patch",
        {"patch": {"allowed_folders": [str(allowed)], "proactivity_level": "notice"}},
    )
    rpc("watches.create", {"kind": "folder", "target": {"path": str(allowed)}, "name": "W"})
    rpc("agent.stop")
    assert app.watches.tick() == 0
    assert rpc("watches.set_paused", {"paused": False}) == {"halted": False}
    assert app.watches.tick() > 0
    assert rpc("watches.set_paused", {"paused": True}) == {"halted": True}


def test_changing_an_act_routine_needs_a_new_rehearsal(
    app: Any, rpc: FakeServer, allowed: Path
) -> None:
    rpc(
        "settings.patch", {"patch": {"allowed_folders": [str(allowed)], "proactivity_level": "act"}}
    )
    routine = [{"tool": "write_file", "args": {"path": str(allowed / "a.txt"), "content": "x"}}]
    watch = rpc(
        "watches.create",
        {"kind": "folder", "target": {"path": str(allowed)}, "name": "W",
         "predicate": {"routine": routine}, "level": "suggest"},
    )["watch"]  # fmt: skip
    approve = {"watch_id": watch["id"], "level": "act", "confirm": True}
    shown = rpc("proactive.approve_proposal", {**approve, "confirm": False})["rehearsal"]
    rpc("proactive.approve_proposal", {
        **approve, "revision": watch["revision"], "dry_run_hash": shown["dry_run_hash"],
    })  # fmt: skip
    other = [{"tool": "write_file", "args": {"path": str(allowed / "b.txt"), "content": "y"}}]
    changed = rpc("watches.update", {"watch_id": watch["id"], "predicate": {"routine": other}})[
        "watch"
    ]
    assert changed["level"] == "suggest"


def test_a_task_wakes_a_parked_model_through_the_arbiter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.runtime.llama import LlamaServer
    from spa_model import ModelResponse, ScriptedBackend

    woke: list[float] = []

    def ensure_warm(self: LlamaServer, timeout_s: float = 60.0, cancelled: object = None) -> bool:
        assert callable(cancelled), "a task's wait for the model must follow Stop"
        woke.append(timeout_s)
        self.status = {"state": "ready", "alias": "test", "detail": ""}
        self.backend = ScriptedBackend(lambda m, t: ModelResponse.of_text("Hello again."))  # type: ignore[assignment]
        return True

    monkeypatch.setattr(LlamaServer, "ensure_warm", ensure_warm)
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    app = Application(tmp_path / "data")
    try:
        app.settings.outcome_check = False
        app.model.status = {"state": "standby", "alias": "test", "detail": "", "reason": "idle"}
        assert app.resources()["standby_reason"] == "idle"
        server = FakeServer()
        RpcHandlers(app).register(server)  # type: ignore[arg-type]
        server("instruction.submit", {"text": "hello"})
        end = time.monotonic() + 10
        while time.monotonic() < end and (app.agent.busy or not woke):
            time.sleep(0.02)
        assert woke, "the parked model was not woken"
        assert app.model.status["state"] == "ready"
        events = app.chats.current()["events"]
        done = [e["params"] for e in events if e["method"] == "task.completed"]
        assert done and done[-1]["answer"] == "Hello again.", events
        assert app.arbiter.active_leases == 0  # the task's hold ended with it
    finally:
        app.memory.close()
        app.watch_store.close()
