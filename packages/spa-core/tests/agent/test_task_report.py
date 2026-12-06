"""The task report and Undo task (ADR-0045)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.chats import ChatSession
from spa_core.agent.undo import TaskUndo
from spa_core.storage.audit import AuditLog
from spa_core.storage.chats import ChatStore
from spa_core.tools.base import tool
from spa_model import ModelResponse


def test_a_task_that_changed_files_ends_with_a_report(harness, tmp_path: Path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    old = ok / "old.txt"
    old.write_text("x")
    h = harness(
        [
            ModelResponse.of_call(
                "copy_file", {"source": str(old), "destination": str(ok / "copy.txt")}
            ),
            ModelResponse.of_call(
                "move_file", {"source": str(old), "destination": str(ok / "renamed.txt")}
            ),
            ModelResponse.of_text("Done."),
        ],
    )
    h.agent.submit("tidy up")
    report = h.wait_for("task.report")
    assert [c["kind"] for c in report["changes"]] == ["created", "moved"]
    assert report["undoable"] is True and report["undo_key"]
    assert report["untracked"] == []
    assert "record" not in report["changes"][0]  # the Recycle Bin's own names stay inside
    assert [key for key, _ in h.changes] == [report["undo_key"]] * 2
    m = h.methods()
    assert m.index("task.completed") < m.index("task.report")


def test_a_plain_question_gets_no_report(harness) -> None:
    h = harness([ModelResponse.of_text("Hello!")])
    h.agent.submit("hi")
    h.wait_for("task.completed")
    assert "task.report" not in h.methods()


def test_actions_spa_cannot_track_are_named(harness, tmp_path: Path) -> None:
    ran: list[str] = []
    paint = tool(
        "paint_wall",
        "Paints a wall.",
        {"type": "object", "properties": {}},
        risk="reversible",
        run=lambda a: ran.append("x") or "Painted.",
        side_effects=("apps",),
        source="Test app",
    )
    h = harness(
        [ModelResponse.of_call("paint_wall", {}), ModelResponse.of_text("Done.")], extra=[paint]
    )
    h.settings.approval_mode = "auto"
    h.agent.submit("paint it")
    report = h.wait_for("task.report")
    assert report["changes"] == [] and report["undoable"] is False
    assert report["untracked"] == [{"tool": "paint_wall", "source": "Test app", "count": 1}]


# ---- Undo task ---------------------------------------------------------------------------------
class Stub:
    busy = False


def _undo_setup(tmp_path: Path) -> tuple[TaskUndo, ChatSession, ChatStore, list[tuple[str, Any]]]:
    store = ChatStore(tmp_path / "chats.db")
    emitted: list[tuple[str, Any]] = []
    session = ChatSession(
        store, emit=lambda m, p: emitted.append((m, p)), load_history=lambda *a: None,
        busy=lambda: Stub.busy,
    )  # fmt: skip
    session.record("instruction.received", {"task_id": "t1", "text": "tidy"})
    undo = TaskUndo(
        session, busy=lambda: Stub.busy, audit=AuditLog(tmp_path / "audit.jsonl"),
        emit=lambda m, p: emitted.append((m, p)),
    )  # fmt: skip
    return undo, session, store, emitted


def test_undo_task_reverses_the_changes_once(harness, tmp_path: Path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    f = ok / "notes.txt"
    f.write_text("keep")
    undo, session, store, emitted = _undo_setup(tmp_path)
    h = harness(
        [ModelResponse.of_call("delete_file", {"path": str(f)}), ModelResponse.of_text("Gone.")],
    )
    h.agent._record_change = session.record_change  # the chat that is open in the app
    h.agent.submit("delete notes")
    h.agent.respond(h.wait_for("approval.requested")["approval_id"], "approve")
    key = h.wait_for("task.report")["undo_key"]
    assert not f.exists()

    result = undo.undo(key)
    assert f.read_text() == "keep"
    assert result["undone"] == 1 and result["skipped"] == []
    assert ("task.undone", result) in emitted
    stored = [e for e in store.events(session.active or "") if e["method"] == "task.undone"]
    assert stored and stored[0]["params"]["undo_key"] == key  # a reopened chat shows it
    with pytest.raises(ValueError, match="already"):
        undo.undo(key)


def test_undo_waits_for_the_running_task(tmp_path: Path) -> None:
    undo, *_ = _undo_setup(tmp_path)
    Stub.busy = True
    try:
        with pytest.raises(RuntimeError, match="Wait"):
            undo.undo("abc")
    finally:
        Stub.busy = False


def test_changes_are_deleted_with_their_chat(tmp_path: Path) -> None:
    _, session, store, _ = _undo_setup(tmp_path)
    chat = session.active or ""
    session.record_change("k1", {"kind": "created", "path": "C:/x.txt"})
    assert store.changes(chat, "k1")
    session.delete(chat)
    assert store.changes(chat, "k1") == []
