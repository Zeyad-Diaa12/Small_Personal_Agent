"""The first start after the upgrade cleans what SPA kept, and Undo still works (ADR-0073).
No model, no network."""

from __future__ import annotations

import json
import random
import string
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_core.tools.changes import Journal, recording, writing

_LETTERS = string.ascii_letters + string.digits
KEY = "sk-" + "".join(random.Random(31).choices(_LETTERS, k=40))  # noqa: S311 - made up


class FakeServer:
    def __init__(self) -> None:
        self.methods: dict[str, Any] = {}

    def handle(self, name: str, fn: Any) -> None:
        self.methods[name] = fn

    def __call__(self, name: str, params: dict[str, Any] | None = None) -> Any:
        return self.methods[name](params or {})


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "data"))
    from spa_core.app import Application

    application = Application(tmp_path / "data")
    application.server.emit = lambda m, p: None  # type: ignore[method-assign]
    try:
        yield application
    finally:
        application.watches.stop()
        application.memory.close()
        application.chats.close()
        application.watch_store.close()


def _tidy(app: Any, until: Callable[[], bool]) -> None:
    """Run what the app runs in the background after it starts, then close it."""
    worker = threading.Thread(target=app._tidy_log, daemon=True)
    worker.start()
    end = time.monotonic() + 20
    while not until():
        assert time.monotonic() < end
        time.sleep(0.01)
    app._closing.set()
    worker.join(10)
    assert not worker.is_alive()


def test_the_first_start_cleans_old_data_and_undo_still_works(app: Any, tmp_path: Path) -> None:
    server = FakeServer()
    RpcHandlers(app).register(server)  # type: ignore[arg-type]
    old = {"time": app.audit.write("core_started")["time"], "kind": "tool_result",
           "tool": "read_file", "ok": True, "result": f"api_key={KEY}"}  # fmt: skip
    with app.audit.path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(old) + "\n")
    chat = app.chats.create_proactive_chat("Watch", "Folder", "A file changed")
    with app.chat_store._tx():
        app.chat_store._db.execute(
            "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'event', ?)",
            (chat, json.dumps({"method": "agent.message", "params": {"text": KEY}, "time": 1})),
        )
    target = tmp_path / "notes.txt"
    target.write_text("original", encoding="utf-8")
    journal = Journal(lambda change: app.chats.record_change("key1", change.to_dict(), chat))
    with recording(journal), writing(target):
        target.write_text("changed", encoding="utf-8")

    _tidy(app, app.chat_store.cleaned)

    for path in app.folder.rglob("*"):
        if path.is_file() and path.name != "core.lock":
            assert KEY.encode() not in path.read_bytes(), path.name
    assert server("task.undo", {"undo_key": "key1", "chat_id": chat})["undone"] == 1
    assert target.read_text(encoding="utf-8") == "original"


def _failures(app: Any) -> list[tuple[str, str]]:
    return [
        (e["part"], e.get("error", ""))
        for e in app.audit.tail(200)
        if e["kind"] == "cleanup_failed"
    ]


def test_a_log_that_cannot_be_cleaned_does_not_hold_back_the_chats(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.audit, "upgrade", lambda stop: False)  # a file is held
    _tidy(app, app.chat_store.cleaned)
    assert _failures(app) == [("log", "")]
    assert not app.chat_store.log_cleaned()


def test_a_part_that_raises_is_noted_and_the_other_still_runs(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(stop: Any) -> bool:
        raise OSError("the disk is full")

    monkeypatch.setattr(app.chat_store, "clean", fails)
    _tidy(app, lambda: bool(_failures(app)))
    assert _failures(app) == [("chats", "OSError")]
    assert app.chat_store.log_cleaned() and not app.chat_store.cleaned()


def test_a_failed_part_is_tried_again_while_spa_runs(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core import app as app_module

    monkeypatch.setattr(app_module, "LOG_TIDY_SECONDS", 0.02)
    upgrade, tries = app.audit.upgrade, []

    def held_once(stop: Any) -> bool:
        tries.append(True)
        return len(tries) > 1 and upgrade(stop)

    monkeypatch.setattr(app.audit, "upgrade", held_once)
    _tidy(app, app.chat_store.log_cleaned)
    assert len(tries) == 2


def test_a_log_once_cleaned_is_not_rewritten_again(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean = app.chat_store.clean
    monkeypatch.setattr(app.chat_store, "clean", lambda stop: False)  # chats cut short
    _tidy(app, app.chat_store.log_cleaned)
    app.audit.write("tool_result", tool="find_app", ok=True, result="Calculator")
    monkeypatch.setattr(app.chat_store, "clean", clean)
    app._closing.clear()
    _tidy(app, app.chat_store.cleaned)
    assert [e["result"] for e in app.audit.tail(200) if e["kind"] == "tool_result"] == [
        "Calculator"
    ]
