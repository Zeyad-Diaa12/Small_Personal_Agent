"""How long the log is kept and clearing it, through the real application (ADR-0073).
No model, no network."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_core.config import Settings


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


@pytest.fixture
def rpc(app: Any) -> FakeServer:
    server = FakeServer()
    RpcHandlers(app).register(server)  # type: ignore[arg-type]
    return server


def _old_entry(app: Any, days_ago: int) -> None:
    when = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    line = json.dumps({"time": when, "kind": "old", "days": days_ago}) + "\n"
    app.audit.path.write_text(line, encoding="utf-8")


def _kinds(app: Any) -> list[str]:
    return [e["kind"] for e in app.audit.tail()]


def test_the_log_is_kept_30_days_unless_the_user_chooses() -> None:
    assert Settings().log_days == 30


@pytest.mark.parametrize(
    ("given", "kept"),
    [(7, 7), (30, 30), (90, 90), (0, 0), (14, 30), (-1, 30), ("7", 30), (None, 30),
     (False, 30), (True, 30), (7.0, 30), ([7], 30), ({}, 30)],
)  # fmt: skip
def test_only_the_offered_lengths_are_taken(given: Any, kept: int) -> None:
    assert Settings.from_dict({"log_days": given}).log_days == kept


def test_choosing_a_shorter_time_applies_at_once(app: Any, rpc: FakeServer) -> None:
    _old_entry(app, 20)
    rpc("settings.patch", {"patch": {"log_days": 7}})
    assert app.settings.log_days == 7
    assert "old" not in _kinds(app)


def test_the_log_is_tidied_at_start_and_once_a_day(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from spa_core import app as app_module

    monkeypatch.setattr(app_module, "LOG_TIDY_SECONDS", 0.02)
    _old_entry(app, 40)
    tidy = threading.Thread(target=app._tidy_log, daemon=True)
    tidy.start()
    _wait_until(lambda: "old" not in _kinds(app))
    _old_entry(app, 40)  # ages past the limit while SPA runs
    _wait_until(lambda: "old" not in _kinds(app))
    app._closing.set()
    tidy.join(5)
    assert not tidy.is_alive()


def _wait_until(done: Any) -> None:
    end = time.monotonic() + 5
    while not done():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_the_user_can_clear_the_log(app: Any, rpc: FakeServer) -> None:
    app.audit.write("instruction", text="hello")
    assert rpc("audit.clear") == {"ok": True}
    assert _kinds(app) == ["log_cleared"]


def test_no_tool_clears_the_log_or_changes_how_long_it_is_kept(app: Any) -> None:
    names = {tool.name for tool in app.tools.all()}
    assert not {n for n in names if "audit" in n or "log_days" in n or "settings" in n}
    for tool in app.tools.all():
        properties = tool.spec.input_schema.get("properties", {})
        assert "log_days" not in properties
