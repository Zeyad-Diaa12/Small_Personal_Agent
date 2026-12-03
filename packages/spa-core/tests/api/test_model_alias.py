"""Choosing an existing model file gives it the name SPA knows it by (vision picks by name)."""

from __future__ import annotations

from pathlib import Path

import pytest
from spa_core.config import Settings


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    application = Application(tmp_path)
    application.model.start = lambda settings: None  # type: ignore[method-assign]
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    return application


def _with_model(app, path: str, alias: str | None = None) -> Settings:
    data = app.settings.to_dict()
    data["model"] = {**data["model"], "gguf_path": path, **({"alias": alias} if alias else {})}
    return Settings.from_dict(data)


def test_a_known_model_file_gets_its_name(app, tmp_path: Path) -> None:
    app.apply_settings(_with_model(app, str(tmp_path / "Qwen3.5-2B-Q4_K_M.gguf")))
    assert app.settings.model.alias == "qwen3.5-2b"
    app.apply_settings(_with_model(app, str(tmp_path / "gemma-4-E4B-it-Q4_0.gguf")))
    assert app.settings.model.alias == "gemma-4-e4b"


def test_a_saved_wrong_name_is_corrected_on_start(app, tmp_path: Path) -> None:
    from spa_core.app import Application
    from spa_core.config import save_settings

    wrong = _with_model(app, str(tmp_path / "Qwen3.5-2B-Q4_K_M.gguf"), alias="qwen3.5-4b")
    save_settings(wrong)
    assert Application(tmp_path).settings.model.alias == "qwen3.5-2b"


def test_an_unknown_file_keeps_the_name_it_was_given(app, tmp_path: Path) -> None:
    app.apply_settings(_with_model(app, str(tmp_path / "my-own-model.gguf"), alias="mine"))
    assert app.settings.model.alias == "mine"
