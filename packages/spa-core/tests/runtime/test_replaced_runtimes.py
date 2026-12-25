"""The llama.cpp copies an older version downloaded go once the installer brings them (ADR-0074)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.runtime import setup
from spa_core.runtime.downloads import part_path


def _build(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "ggml.dll").write_bytes(b"x")
    exe = folder / "llama-server.exe"
    exe.write_bytes(b"x")
    return exe


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("SPA_BUNDLED_LLAMA", "SPA_BUNDLED_LLAMA_VULKAN"):
        monkeypatch.delenv(name, raising=False)
    folder = tmp_path / "data"
    _build(setup.runtime_folder(folder))
    _build(setup.vulkan_folder(folder))
    return folder


def _install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str) -> dict[str, Path]:
    made = {name: _build(tmp_path / "app" / name) for name in names}
    variables = {"llama": "SPA_BUNDLED_LLAMA", "llama-vulkan": "SPA_BUNDLED_LLAMA_VULKAN"}
    for name, exe in made.items():
        monkeypatch.setenv(variables[name], str(exe))
    return made


def test_nothing_goes_when_the_app_brings_no_copy(data: Path) -> None:
    own = str(setup.vulkan_folder(data) / "llama-server.exe")
    assert setup.bundled_copy(own, data) == own
    assert setup.remove_replaced(data, "")
    assert setup.runtime_folder(data).is_dir() and setup.vulkan_folder(data).is_dir()


def test_only_the_build_the_app_brings_is_replaced(data, tmp_path, monkeypatch) -> None:
    app = _install(tmp_path, monkeypatch, "llama")
    cpu = str(setup.runtime_folder(data) / "llama-server.exe")
    gpu = str(setup.vulkan_folder(data) / "llama-server.exe")
    assert setup.bundled_copy(cpu, data) == str(app["llama"])
    assert setup.bundled_copy(gpu, data) == gpu
    assert setup.remove_replaced(data, gpu)
    assert not setup.runtime_folder(data).exists() and setup.vulkan_folder(data).is_dir()


def test_downloads_go_and_the_users_own_builds_stay(data, tmp_path, monkeypatch) -> None:
    _install(tmp_path, monkeypatch, "llama", "llama-vulkan")
    archive = data / "runtime" / setup.RUNTIME_VULKAN.local
    archive.write_bytes(b"x")
    part_path(setup.RUNTIME, data / "runtime" / setup.RUNTIME.local).write_bytes(b"x")
    mine = _build(data / "runtime" / "my-own-build")
    assert setup.bundled_copy(str(mine), data) == str(mine)
    assert setup.remove_replaced(data, str(mine))
    assert [p.name for p in (data / "runtime").iterdir()] == ["my-own-build"]


def test_a_copy_the_settings_still_name_stays(data, tmp_path, monkeypatch) -> None:
    _install(tmp_path, monkeypatch, "llama", "llama-vulkan")
    gpu = setup.vulkan_folder(data) / "llama-server.exe"
    assert setup.remove_replaced(data, str(gpu))
    assert gpu.is_file() and not setup.runtime_folder(data).exists()


def test_a_copy_that_still_runs_stays_whole(data, tmp_path, monkeypatch) -> None:
    _install(tmp_path, monkeypatch, "llama", "llama-vulkan")
    real = Path.unlink

    def refuse(self: Path, missing_ok: bool = False) -> None:
        if self == setup.vulkan_folder(data) / "llama-server.exe":
            raise PermissionError("in use")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    assert not setup.remove_replaced(data, "")
    assert (setup.vulkan_folder(data) / "ggml.dll").is_file()  # not half of it
    assert not setup.runtime_folder(data).exists()


# ---- in the app ------------------------------------------------------------------------------
def _saved(data: Path) -> str:
    return json.loads((data / "config.json").read_text(encoding="utf-8"))["model"]["llama_server"]


def _app(data: Path, monkeypatch: pytest.MonkeyPatch, llama_server: Path) -> Any:
    from spa_core.app import Application
    from spa_core.config import Settings, save_settings

    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    settings = Settings()
    settings.model.llama_server = str(llama_server)
    save_settings(settings)
    return Application(data)


def test_an_upgrade_moves_the_settings_then_removes_the_old_copy(
    data, tmp_path, monkeypatch
) -> None:
    bundled = _install(tmp_path, monkeypatch, "llama", "llama-vulkan")
    old = setup.vulkan_folder(data) / "llama-server.exe"
    app = _app(data, monkeypatch, old)
    assert app.settings.model.llama_server == str(bundled["llama-vulkan"]) == _saved(data)
    assert old.is_file()  # it goes in the background, once the settings are saved
    app._clean_old_data()
    assert not (data / "runtime").exists()


def test_settings_that_could_not_be_saved_keep_the_old_copy(data, tmp_path, monkeypatch) -> None:
    from spa_core import app as app_module

    _install(tmp_path, monkeypatch, "llama", "llama-vulkan")

    def full(_settings: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(app_module, "save_settings", full)
    old = setup.vulkan_folder(data) / "llama-server.exe"
    app = _app(data, monkeypatch, old)
    app._clean_old_data()
    assert old.is_file() and app.settings.model.llama_server == str(old) == _saved(data)
