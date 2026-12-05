"""Switching between the local model and a cloud model (ADR-0043), through the application."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.config import Settings
from spa_core.runtime.cloud import CloudModels
from spa_core.storage.secrets import SecretStore


class FakeLlama:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.status: dict[str, Any] = {"state": "ready", "alias": "qwen3.5-4b", "detail": ""}
        self.backend = "local-backend"

    def start(self, settings: Any) -> None:
        self.calls.append("start")

    def stop(self, *args: Any) -> None:
        self.calls.append("stop")


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    application = Application(tmp_path)
    application.secrets = SecretStore()
    application.cloud = CloudModels(application.secrets, application.audit)
    application.model = FakeLlama()  # type: ignore[assignment]
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    return application


def with_cloud(app: Any, **cloud: Any) -> Settings:
    data = app.settings.to_dict()
    data["cloud"].update(cloud)
    return Settings.from_dict(data)


def test_a_cloud_model_replaces_the_local_one_until_the_user_switches_back(app, tmp_path) -> None:
    events: list[tuple[str, Any]] = []
    app.server.emit = lambda method, params: events.append((method, params))
    app.cloud_set_key("openrouter", "sk-or-very-secret")
    app.apply_settings(with_cloud(app, provider="openrouter", openrouter_model="a/b"))
    assert app.model.calls == ["stop"]  # the local model's memory is freed
    status = app.model_status()
    assert status["state"] == "ready" and status["label"] == "Cloud · OpenRouter · a/b"
    assert ("model.status", status) in events
    backend = app._backend()
    assert backend is not None and backend != "local-backend"
    assert app.settings.for_agent().model.alias == "a/b"
    app.restart_model()
    with pytest.raises(ValueError, match="this computer"):
        app.start_measure()
    assert app.model.calls == ["stop"]  # nothing starts llama-server under a cloud model
    shown = json.dumps([app.state(), app.cloud_status(), app.settings.to_dict()])
    assert "sk-or-very-secret" not in shown
    assert "sk-or-very-secret" not in (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "sk-or-very-secret" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")

    app.apply_settings(with_cloud(app, provider=""))
    assert app.model.calls == ["stop", "start"]
    assert app._backend() == "local-backend" and app.model_status()["alias"] == "qwen3.5-4b"


def test_a_cloud_choice_without_its_key_is_not_ready(app) -> None:
    app.apply_settings(with_cloud(app, provider="openrouter", openrouter_model="a/b"))
    assert app._backend() is None
    status = app.model_status()
    assert status["state"] == "missing" and "OpenRouter key" in status["detail"]
