"""The Model page's list: every catalog model, where it runs here, and choosing one."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.config import ModelSettings
from spa_core.runtime import profiles, setup
from spa_core.runtime.hardware import Hardware
from spa_core.runtime.llama import missing_detail

LAPTOP = Hardware(32, 24, "RTX 4060", 8, False, 16)
SMALL = Hardware(8, 8, None, 0, False, 4)


def _vulkan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "vk"
    folder.mkdir()
    (folder / "ggml-vulkan.dll").touch()
    exe = folder / "llama-server.exe"
    exe.touch()
    monkeypatch.setenv("SPA_BUNDLED_LLAMA_VULKAN", str(exe))
    return exe


def _rows(hw: Hardware, tmp_path: Path, **model: Any) -> dict[str, dict[str, Any]]:
    current = ModelSettings(**model)
    return {r["alias"]: r for r in profiles.catalog(hw, current, tmp_path)}


def test_every_catalog_model_is_offered_with_a_pinned_download() -> None:
    assert {m.alias for m in profiles.CATALOG} == set(setup.WEIGHTS)
    for m in profiles.CATALOG:
        spec = setup.WEIGHTS[m.alias]
        assert spec.local == m.file and spec.url.startswith("https://huggingface.co/")
        assert len(spec.sha256) == 64 and spec.revision and m.label and m.blurb
    assert setup.weight_alias("qwen") == "qwen3.5-2b"  # older companions ask by family
    assert setup.weight_alias("gemma-4-e4b") == "gemma-4-e4b"
    with pytest.raises(ValueError):
        setup.weight_alias("llama-70b")


def test_the_best_fit_is_the_largest_model_the_gpu_holds(tmp_path, monkeypatch) -> None:
    _vulkan(tmp_path, monkeypatch)
    rows = _rows(LAPTOP, tmp_path)
    assert {a: r["runs"] for a, r in rows.items()} == {
        "qwen3.5-2b": "gpu", "qwen3.5-4b": "gpu", "qwen3.5-9b": "gpu",
        "gemma-4-e2b": "gpu", "gemma-4-e4b": "gpu",
    }  # fmt: skip
    assert [a for a, r in rows.items() if r["recommended"]] == ["qwen3.5-9b", "gemma-4-e4b"]
    assert not any(r["on_disk"] or r["current"] for r in rows.values())


def test_vision_counts_and_a_small_computer_gets_a_small_model(tmp_path, monkeypatch) -> None:
    _vulkan(tmp_path, monkeypatch)
    # With vision on, the 9B model no longer fits 8 GB entirely: it runs partly on the GPU.
    seeing = _rows(LAPTOP, tmp_path, vision={"qwen3.5-9b": True})
    assert seeing["qwen3.5-9b"]["runs"] == "partial" and seeing["qwen3.5-4b"]["recommended"]
    # No GPU runtime and 8 GB of memory: the 4B model is too big, the 2B model is the pick.
    monkeypatch.delenv("SPA_BUNDLED_LLAMA_VULKAN")
    small = _rows(SMALL, tmp_path)
    assert small["qwen3.5-2b"]["runs"] == "cpu" and small["qwen3.5-2b"]["recommended"]
    assert small["qwen3.5-4b"]["runs"] == "too_big"


def test_model_files_are_found_in_spas_folder_and_next_to_the_current_one(tmp_path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "Qwen3.5-2B-Q4_K_M.gguf").write_bytes(b"x")
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "Qwen3.5-4B-Q4_K_M.gguf").write_bytes(b"x")
    rows = _rows(SMALL, tmp_path, gguf_path=str(mine / "Qwen3.5-4B-Q4_K_M.gguf"), context=8192)
    assert rows["qwen3.5-2b"]["on_disk"] and rows["qwen3.5-4b"]["on_disk"]
    assert rows["qwen3.5-4b"]["current"] and rows["qwen3.5-4b"]["context"] == 8192
    assert not rows["qwen3.5-9b"]["on_disk"]


def test_a_model_on_the_cpu_is_offered_the_gpu(tmp_path, monkeypatch) -> None:
    _vulkan(tmp_path, monkeypatch)
    (tmp_path / "models").mkdir()
    file = tmp_path / "models" / "Qwen3.5-4B-Q4_K_M.gguf"
    file.write_bytes(b"x")

    def sized(m, path, context, hw, current, folder):  # what the file says fits the GPU
        return profiles.Setup(m.alias, m.file, context, 33, 16, layers_total=33, device="Vulkan1")

    monkeypatch.setattr(profiles, "setup_for", sized)
    on_cpu = _rows(LAPTOP, tmp_path, gguf_path=str(file), gpu_layers=0)["qwen3.5-4b"]
    assert on_cpu["runs"] == "cpu" and on_cpu["better"] == "gpu"  # offered, not assumed
    on_gpu = _rows(LAPTOP, tmp_path, gguf_path=str(file), gpu_layers=33)["qwen3.5-4b"]
    assert on_gpu["runs"] == "gpu" and on_gpu["better"] == ""


def test_a_model_that_cannot_start_says_why(tmp_path: Path) -> None:
    exe = tmp_path / "llama-server.exe"
    exe.touch()
    assert "No model is chosen" in missing_detail(exe, ModelSettings(gguf_path=""))
    gone = ModelSettings(gguf_path=str(tmp_path / "Qwen3.5-2B-Q4_K_M.gguf"))
    assert (
        missing_detail(exe, gone)
        == "The model file Qwen3.5-2B-Q4_K_M.gguf is not on this computer."
    )
    there = tmp_path / "m.gguf"
    there.write_bytes(b"x")
    assert "runtime is not installed" in missing_detail(None, ModelSettings(gguf_path=str(there)))
    assert missing_detail(exe, ModelSettings(gguf_path=str(there))) == ""


# ---- choosing a model ------------------------------------------------------------------------
def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from spa_core.app import Application

    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    # Windows rules: only a Vulkan, CUDA or ROCm build reaches a GPU (elsewhere any build may).
    monkeypatch.setattr(profiles, "sys", SimpleNamespace(platform="win32"))
    cpu = tmp_path / "cpu"
    cpu.mkdir()
    (cpu / "llama-server.exe").touch()
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(cpu / "llama-server.exe"))
    app = Application(tmp_path)
    monkeypatch.setattr(app.model, "start", lambda settings: None)
    return app


def test_choosing_a_model_on_disk_applies_it_in_one_step(tmp_path, monkeypatch) -> None:
    app = _app(tmp_path, monkeypatch)
    (tmp_path / "models").mkdir()
    file = tmp_path / "models" / "Qwen3.5-4B-Q4_K_M.gguf"
    file.write_bytes(b"x")
    assert app.use_model("qwen3.5-4b", 32768) == {"downloading": False, "started": True}
    m = app.settings.model
    assert (m.alias, m.gguf_path, m.context) == ("qwen3.5-4b", str(file), 32768)
    assert m.gpu_layers == 0 and m.threads  # no GPU runtime here: the CPU, all its cores
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved["model"]["alias"] == "qwen3.5-4b"  # saved, nothing left for the user to Save
    # Changing only the chat memory keeps the model.
    app.use_model("qwen3.5-4b", 8192)
    assert app.settings.model.context == 8192 and app.settings.model.alias == "qwen3.5-4b"


def test_choosing_a_missing_model_starts_its_download(tmp_path, monkeypatch) -> None:
    app = _app(tmp_path, monkeypatch)
    asked: list[tuple[str, int | None]] = []

    def download(key: str, context: int | None = None) -> dict[str, bool]:
        asked.append((key, context))
        return {"started": True}

    monkeypatch.setattr(app, "start_inference_setup", download)
    assert app.use_model("gemma-4-e4b") == {"downloading": True, "started": True}
    assert asked == [("gemma-4-e4b", 16384)]
    with pytest.raises(ValueError):
        app.use_model("not-a-model")


def test_vision_turns_on_only_with_its_file(tmp_path, monkeypatch) -> None:
    app = _app(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Download the vision file"):
        app.set_vision("qwen3.5-4b", True)
    app.set_vision("qwen3.5-4b", False)
    assert not app.settings.model.vision.get("qwen3.5-4b")
