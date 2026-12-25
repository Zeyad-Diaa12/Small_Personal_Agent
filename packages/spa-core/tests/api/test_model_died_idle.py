"""A model program that died while no task ran is started again by the next task (ADR-0075)."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from spa_core.config import ModelSettings
from spa_core.runtime import llama

FAKE = Path(__file__).parents[1] / "runtime" / "fake_llama.py"
PYTHON = str(getattr(sys, "_base_executable", sys.executable))


def until(what: Callable[[], object], seconds: float = 15) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.02)


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(llama, "available_runtime", lambda folder, chosen: Path(PYTHON))
    monkeypatch.setattr(llama, "missing_detail", lambda binary, m: "")
    monkeypatch.setattr(
        llama,
        "server_args",
        lambda binary, m, port: [str(binary), str(FAKE), str(port), m.gguf_path],
    )
    monkeypatch.setattr(llama, "server_env", lambda binary, m, key: dict(os.environ))
    from spa_core.app import Application

    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"replies": [{"say": "Hello."}]}), "utf-8")
    application = Application(tmp_path)
    application.model.start(ModelSettings(alias="fake", gguf_path=str(plan), llama_server="fake"))
    until(lambda: application.model.status["state"] == "ready")
    yield application
    application.agent.cancel()
    application.model.stop()


def starts(app: Any) -> int:
    return len((app.folder / "plan.starts").read_text("utf-8").split())


def test_the_next_task_starts_a_model_that_died_meanwhile(app: Any) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    app.server.emit = lambda method, params: events.append((method, params))
    app.model._proc.kill()
    until(lambda: app.model.status["state"] == "error")

    app.agent.submit("hello")
    until(lambda: any(m in ("task.completed", "task.failed") for m, _ in events))
    method, params = next((m, p) for m, p in events if m in ("task.completed", "task.failed"))
    assert method == "task.completed" and params["answer"] == "Hello."
    assert starts(app) == 2


def test_a_model_that_is_fine_or_was_stopped_is_left_alone(app: Any) -> None:
    began = time.monotonic()
    app._start_dead_model()
    app.model.stop()
    app._start_dead_model()
    assert starts(app) == 1 and time.monotonic() - began < 5
    assert app.model.status["state"] == "stopped"


def test_the_local_model_stays_off_under_a_cloud_model(app: Any) -> None:
    app.model._proc.kill()
    until(lambda: app.model.status["state"] == "error")
    app.settings.cloud.provider = "openrouter"
    app._start_dead_model()
    assert starts(app) == 1
