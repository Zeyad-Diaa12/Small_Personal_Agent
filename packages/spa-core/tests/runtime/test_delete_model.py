"""Deleting a downloaded model that SPA does not use (ADR-0074)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.runtime import setup
from spa_core.runtime.downloads import part_path, remove_interrupted
from spa_core.runtime.profiles import PROJECTORS

USED, OTHER = "qwen3.5-4b", "qwen3.5-9b"


def _put(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from spa_core.app import Application
    from spa_core.config import Settings

    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    application = Application(tmp_path)
    monkeypatch.setattr(application.model, "start", lambda settings: None)
    data = application.settings.to_dict()
    data["model"]["gguf_path"] = str(_put(tmp_path / "models" / setup.WEIGHTS[USED].local))
    application.apply_settings(Settings.from_dict(data))
    return application


def _row(app: Any, alias: str) -> dict[str, Any]:
    return next(r for r in app.model_catalog()["models"] if r["alias"] == alias)


def _events(folder: Path, kind: str) -> list[dict[str, Any]]:
    lines = (folder / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, lines) if kind in e.values()]


def test_a_model_goes_with_its_vision_file_and_settings(app, tmp_path) -> None:
    from spa_core.config import Settings

    weights = _put(tmp_path / "models" / setup.WEIGHTS[OTHER].local, 100)
    vision = _put(tmp_path / "models" / "projectors" / PROJECTORS[OTHER].local, 20)
    kept = _put(tmp_path / "models" / "projectors" / PROJECTORS[USED].local)
    data = app.settings.to_dict()
    data["model"]["projectors"] = {OTHER: str(vision), USED: str(kept)}
    data["model"]["vision"] = {OTHER: True, USED: True}
    app.apply_settings(Settings.from_dict(data))

    assert _row(app, OTHER)["own_bytes"] == 120
    assert app.delete_model(OTHER) == {"freed": 120}
    assert not weights.exists() and not vision.exists() and kept.is_file()
    assert app.settings.model.projectors == {USED: str(kept)}
    assert app.settings.model.vision == {USED: True}
    row = _row(app, OTHER)
    assert not row["on_disk"] and row["own_bytes"] == 0
    [event] = _events(tmp_path, "model_deleted")
    assert (event["model"], event["bytes"], event["by"]) == (OTHER, 120, "user")


def test_a_file_in_the_users_own_folder_is_never_offered_or_deleted(app, tmp_path) -> None:
    from spa_core.config import Settings

    mine = _put(tmp_path / "mine" / setup.WEIGHTS[USED].local)
    neighbour = _put(tmp_path / "mine" / setup.WEIGHTS[OTHER].local)
    data = app.settings.to_dict()
    data["model"]["gguf_path"] = str(mine)
    app.apply_settings(Settings.from_dict(data))
    row = _row(app, OTHER)
    assert row["on_disk"] and row["path"] == str(neighbour) and row["own_bytes"] == 0
    with pytest.raises(ValueError, match="nothing to delete"):
        app.delete_model(OTHER)
    assert neighbour.is_file()


def test_the_model_in_use_stays(app, tmp_path, monkeypatch) -> None:
    assert _row(app, USED)["own_bytes"] == 0
    with pytest.raises(ValueError, match="uses this model"):
        app.delete_model(USED)
    # A harder step can load a larger model that the settings do not name (ADR-0072).
    weights = _put(tmp_path / "models" / setup.WEIGHTS[OTHER].local)
    app.model.status = {"state": "ready", "alias": OTHER, "detail": ""}
    with pytest.raises(ValueError, match="uses this model"):
        app.delete_model(OTHER)
    assert weights.is_file()


def test_deleting_waits_for_tasks_tests_and_downloads(app, tmp_path, monkeypatch) -> None:
    weights = _put(tmp_path / "models" / setup.WEIGHTS[OTHER].local)
    app.setup.setup_status = {"state": "configuring", "alias": OTHER}
    with pytest.raises(ValueError, match="download"):
        app.delete_model(OTHER)
    app.setup.setup_status = {"state": "idle"}
    monkeypatch.setattr(app.downloads, "current", lambda: {"file": "x"})
    with pytest.raises(ValueError, match="download"):
        app.delete_model(OTHER)
    monkeypatch.setattr(app.downloads, "current", lambda: None)
    app.setup.measure_status = {"state": "measuring"}
    with pytest.raises(ValueError, match="speed test"):
        app.delete_model(OTHER)
    app.setup.measure_status = {"state": "idle"}
    monkeypatch.setattr(app.setup, "_agent_busy", lambda: True)
    with pytest.raises(ValueError, match="task"):
        app.delete_model(OTHER)
    assert weights.is_file()
    with pytest.raises(ValueError, match="does not know"):
        app.delete_model("qwen")  # a family is not one model


def test_a_paused_download_can_be_thrown_away(app, tmp_path) -> None:
    spec = setup.WEIGHTS[OTHER]
    part = _put(part_path(spec, tmp_path / "models" / spec.local), 50)
    app.setup.setup_status = {"state": "paused", "alias": OTHER}
    row = _row(app, OTHER)
    assert not row["on_disk"] and row["own_bytes"] == 50
    assert app.delete_model(OTHER) == {"freed": 50}
    assert not part.exists() and app.setup.setup_status == {"state": "idle"}


def test_a_file_windows_holds_is_reported_and_nothing_else_goes(app, tmp_path, monkeypatch) -> None:
    weights = _put(tmp_path / "models" / setup.WEIGHTS[OTHER].local)
    vision = _put(tmp_path / "models" / "projectors" / PROJECTORS[OTHER].local)
    real = Path.unlink

    def refuse(self: Path, missing_ok: bool = False) -> None:
        if self == weights:
            raise PermissionError("in use")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    with pytest.raises(ValueError, match="another program"):
        app.delete_model(OTHER)
    assert weights.is_file() and vision.is_file()


def test_the_catalog_names_the_model_spa_switches_to(app, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(app.models, "available_step_up", lambda: OTHER)
    assert app.model_catalog()["step_up"] == OTHER


def test_the_companion_can_ask_for_it() -> None:
    from spa_core.api.routers import model_rpc

    handlers: dict[str, Any] = {}
    server = SimpleNamespace(handle=lambda name, fn: handlers.__setitem__(name, fn))
    asked: list[str] = []
    app = SimpleNamespace(delete_model=lambda alias: asked.append(alias) or {"freed": 1})
    model_rpc.register(server, app)  # type: ignore[arg-type]
    assert handlers["model.delete"]({"model": OTHER}) == {"freed": 1} and asked == [OTHER]


# ---- a download that was cut off -------------------------------------------------------------
def test_half_a_file_of_a_killed_download_goes_at_the_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.app import Application

    spec = setup.WEIGHTS[OTHER]
    paused = _put(part_path(spec, tmp_path / "models" / spec.local))
    other = _put(tmp_path / "models" / "notes.part")
    cut = [
        _put(tmp_path / folder / "tmpab12cd_4.part")
        for folder in ("models", "models/projectors", "runtime")
    ]
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    Application(tmp_path)
    assert not any(p.exists() for p in cut)
    assert paused.is_file() and other.is_file()  # a paused download goes on where it stopped
    remove_interrupted(tmp_path / "nowhere")
