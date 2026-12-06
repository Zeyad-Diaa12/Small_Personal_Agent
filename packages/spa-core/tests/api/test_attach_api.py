"""Attachments through the companion's request and the saved chat (ADR-0049)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_model import ModelResponse, ScriptedBackend

from .test_undo_api import FakeServer, _wait


def test_an_attached_file_is_named_in_the_saved_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    app = Application(tmp_path / "data")
    try:
        f = tmp_path / "plan.txt"
        f.write_text("x", encoding="utf-8")
        app.agent._backend = lambda: ScriptedBackend([ModelResponse.of_text("Read it.")])
        server = FakeServer()
        RpcHandlers(app).register(server)  # type: ignore[arg-type]

        submit = server.methods["instruction.submit"]
        with pytest.raises(ValueError, match="list"):
            submit({"text": "x", "attachments": "nope"})
        # The model in tests cannot see, so an image is refused before anything starts.
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n-pixels").decode()
        with pytest.raises(ValueError, match="cannot see images"):
            submit({"attachments": [{"kind": "image", "mime": "image/png", "data": png}]})

        submit({"attachments": [{"kind": "file", "path": str(f)}]})
        _wait(lambda: not app.agent.busy and app.agent._history)
        events = app.chats.current()["events"]
        received = [e["params"] for e in events if e["method"] == "instruction.received"]
        assert len(received) == 1 and received[0]["text"] == ""
        assert received[0]["attachments"] == [{"kind": "file", "name": "plan.txt", "path": str(f)}]
        assert app.agent._history[0].content == f"[Attached by the user:\n- file: {f}]"
    finally:
        app.memory.close()
