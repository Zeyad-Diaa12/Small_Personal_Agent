"""Undo task through the real application and the companion's request (ADR-0045)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_model import ModelResponse, ScriptedBackend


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
