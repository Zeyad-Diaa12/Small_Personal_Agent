"""Undo task through the real application and the companion's request (ADR-0045)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_core.tools.changes import Journal, recording, remove, writing
from spa_model import Message, ModelResponse, ScriptedBackend


class FakeServer:
    def __init__(self) -> None:
        self.methods: dict[str, Any] = {}

    def handle(self, name: str, fn: Any) -> None:
        self.methods[name] = fn


def _wait(check: Any, timeout: float = 5.0) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_delete_then_undo_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    app = Application(tmp_path / "data")
    try:
        work = tmp_path / "work"
        work.mkdir()
        f = work / "notes.txt"
        f.write_text("keep me", encoding="utf-8")
        script = [
            ModelResponse.of_call("delete_file", {"path": str(f)}),
            ModelResponse.of_text("I deleted notes.txt."),
        ]
        app.agent._backend = lambda: ScriptedBackend(script)  # no model in tests
        server = FakeServer()
        RpcHandlers(app).register(server)  # type: ignore[arg-type]

        server.methods["instruction.submit"]({"text": "delete notes.txt"})
        pending = _wait(lambda: app.agent.snapshot()["pending_approvals"])
        server.methods["approval.respond"](
            {"approval_id": pending[0]["approval_id"], "answer": "approve"}
        )
        events = lambda: app.chats.current()["events"]  # noqa: E731
        report = _wait(lambda: [e for e in events() if e["method"] == "task.report"])
        _wait(lambda: not app.agent.busy)
        assert not f.exists()

        key = report[0]["params"]["undo_key"]
        result = server.methods["tasks.undo"]({"undo_key": key})
        assert result["undone"] == 1
        assert f.read_text(encoding="utf-8") == "keep me"
        assert any(e["method"] == "task.undone" for e in events())
        assert "Undo task" in app.agent._history[-1].content
    finally:
        app.memory.close()


def test_partial_undo_resumes_in_an_inactive_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    app = Application(tmp_path / "data")
    try:
        session = app.chats
        session.record("instruction.received", {"task_id": "active", "text": "My active chat"})
        active = session.active
        assert active is not None
        session.save_history([Message("assistant", "Active answer")])
        other = session.create_proactive_chat("Watch", "Folder", "A file changed")
        assert session.active == active
        first, second = tmp_path / "first.txt", tmp_path / "second.txt"
        for path in (first, second):
            path.write_text("original", encoding="utf-8")
        journal = Journal(lambda change: session.record_change("key", change.to_dict(), other))
        with recording(journal):
            with writing(first):
                first.write_text("replacement", encoding="utf-8")
            remove(second)
        assert session.undoable_tasks(chat_id=active) == []
        assert session.undoable_tasks()[0]["change_count"] == 2
        second.write_text("later work", encoding="utf-8")

        result = app.task_undo.undo("key", chat_id=other)
        assert result["undone"] == 1 and result["remaining"] == 1
        assert result["skipped"][0]["path"] == str(second)
        assert first.read_text(encoding="utf-8") == "original"
        assert second.read_text(encoding="utf-8") == "later work"
        assert session.undoable_tasks()[0]["change_count"] == 1
        assert session.active == active
        assert all(e["method"] != "task.undone" for e in session.current()["events"])

        second.rename(tmp_path / "keep.txt")
        result = app.task_undo.undo("key", chat_id=other)
        assert result["undone"] == 1 and result["remaining"] == 0
        assert second.read_text(encoding="utf-8") == "original"
        assert session.undoable_tasks() == []
        assert session.active == active
        assert [e["method"] for e in session.open(other)["events"]].count("task.undone") == 2
        assert "Undo task" in app.agent._history[-1].content
        with pytest.raises(ValueError, match="already undone"):
            app.task_undo.undo("key", chat_id=other)
    finally:
        app.memory.close()
