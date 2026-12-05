"""The model supervisor keeps prompts on this computer (local-first)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from spa_core.config import ModelSettings
from spa_core.runtime import llama
from spa_core.runtime.llama import LlamaServer


def test_a_gpu_that_cannot_load_the_model_falls_back_to_the_processor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a friend's PC the GPU build stopped while loading, so the model never ran (reported
    2026-12-05). SPA now keeps that log and runs the model on the processor instead."""
    gpu = tmp_path / "vulkan" / "llama-server.exe"
    cpu = tmp_path / "cpu" / "llama-server.exe"
    for exe, dll in ((gpu, "ggml-vulkan.dll"), (cpu, "ggml-cpu.dll")):
        exe.parent.mkdir()
        exe.write_bytes(b"")
        (exe.parent / dll).write_bytes(b"")
    model = tmp_path / "m.gguf"
    model.write_bytes(b"")
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(cpu))
    started: list[list[str]] = []

    class Proc:
        def __init__(self, args: list[str], stdout: Any = None, **kw: Any) -> None:
            started.append(args)
            self.gpu = args[0] == str(gpu)
            if self.gpu:
                stdout.write(b"ggml_vulkan: device lost\n")

        def poll(self) -> int | None:
            return 1 if self.gpu else None

        def wait(self, timeout: float | None = None) -> int:
            release.wait(5)
            return 0

        def terminate(self) -> None: ...

    done, release = threading.Event(), threading.Event()
    seen: list[dict[str, Any]] = []

    def on_status(status: dict[str, Any]) -> None:
        seen.append(status)
        if status["state"] in ("ready", "error"):
            done.set()

    monkeypatch.setattr("spa_core.runtime.llama.subprocess.Popen", Proc)
    monkeypatch.setattr(llama, "_healthy", lambda port: True)

    class Backend:
        def __init__(self, *a: Any, **kw: Any) -> None: ...

        def check(self, timeout_s: float) -> None: ...

    monkeypatch.setattr(llama, "OpenAICompatBackend", Backend)
    server = LlamaServer(tmp_path, on_status)
    m = ModelSettings(
        alias="qwen3.5-2b", gguf_path=str(model), llama_server=str(gpu), gpu_layers=99,
        device="Vulkan0",
    )  # fmt: skip
    server.start(m)
    assert done.wait(5)
    assert seen[-1]["state"] == "ready" and "processor" in seen[-1]["detail"]
    first, second = started
    assert first[0] == str(gpu) and second[0] == str(cpu)
    assert second[second.index("-ngl") + 1] == "0" and "--device" not in second
    assert "device lost" in (tmp_path / "llama-server-gpu.log").read_text()
    release.set()


def test_a_model_server_elsewhere_is_refused(tmp_path: Path) -> None:
    done = threading.Event()
    seen: list[dict[str, Any]] = []

    def on_status(status: dict[str, Any]) -> None:
        seen.append(status)
        if status["state"] != "starting":
            done.set()

    server = LlamaServer(tmp_path, on_status)
    server.start(ModelSettings(external_url="https://models.example.com/v1"))
    assert done.wait(5)
    assert seen[-1]["state"] == "error" and "this computer" in seen[-1]["detail"]
    assert server.backend is None
