"""The model supervisor keeps prompts on this computer (local-first)."""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from spa_core.config import ModelSettings
from spa_core.runtime import llama
from spa_core.runtime.llama import LlamaServer


class _Program:
    """A llama-server process that runs until it is told to die."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.code: int | None = None
        self._ended = threading.Event()

    def poll(self) -> int | None:
        return self.code

    def wait(self, timeout: float | None = None) -> int:
        if not self._ended.wait(timeout):
            raise subprocess.TimeoutExpired("llama-server", timeout or 0)
        assert self.code is not None
        return self.code

    def die(self) -> None:
        self.code = 3
        self._ended.set()

    terminate = kill = die


Managed = tuple[LlamaServer, list[_Program], ModelSettings, Callable[[str], None]]


@pytest.fixture
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A started managed server, its processes, its settings and a wait for a state."""
    processes: list[_Program] = []

    def start(*args: Any, **kwargs: Any) -> _Program:
        processes.append(_Program())
        return processes[-1]

    class Backend:
        def __init__(self, *a: Any, **kw: Any) -> None: ...

        def check(self, timeout_s: float) -> None: ...

    monkeypatch.setattr("spa_core.runtime.llama.subprocess.Popen", start)
    monkeypatch.setattr(llama, "_healthy", lambda port: True)
    monkeypatch.setattr(llama, "OpenAICompatBackend", Backend)
    monkeypatch.setattr(llama, "available_runtime", lambda folder, chosen: tmp_path / "server")
    monkeypatch.setattr(llama, "missing_detail", lambda binary, m: "")
    monkeypatch.setattr(llama, "server_args", lambda binary, m, port: ["server"])
    monkeypatch.setattr(llama, "server_env", lambda binary, m, key: {})
    monkeypatch.setattr(llama, "EXIT_WAIT_S", 0.05, raising=False)
    server = LlamaServer(tmp_path, lambda status: None)
    settings = ModelSettings(alias="a-model", gguf_path=str(tmp_path / "m.gguf"))

    def wait(state: str) -> None:
        end = time.monotonic() + 5
        while server.status["state"] != state:
            assert time.monotonic() < end, f"no {state}: {server.status}"
            time.sleep(0.01)

    server.start(settings)
    wait("ready")
    yield server, processes, settings, wait
    server.stop()


def test_only_a_server_whose_process_ended_is_started_again(managed: Managed) -> None:
    server, processes, _, wait = managed
    served = server.generation
    assert not server.restart_if_dead(served)  # alive, however slow
    processes[0].die()
    assert server.restart_if_dead(served)  # also while the state still says ready
    wait("ready")
    assert len(processes) == 2 and server.generation == served + 1
    assert not server.restart_if_dead(served)  # that generation is gone


@pytest.mark.parametrize(
    "then",
    [
        lambda server, settings: server.stop(),
        lambda server, settings: server.stop("measuring"),
        lambda server, settings: server.unload("idle"),
        lambda server, settings: server.start(settings),
    ],
    ids=["stopped", "speed test", "parked", "switched"],
)
def test_a_server_ended_on_purpose_is_not_started_again(
    managed: Managed, then: Callable[[LlamaServer, ModelSettings], None]
) -> None:
    server, processes, settings, wait = managed
    served = server.generation
    then(server, settings)
    if server.status["state"] == "starting":
        wait("ready")
    started = len(processes)
    assert not server.restart_if_dead(served)
    assert len(processes) == started


def test_a_server_that_never_got_ready_is_not_started_again(
    managed: Managed, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, processes, settings, wait = managed

    def die_while_loading(*args: Any, **kwargs: Any) -> _Program:
        processes.append(_Program())
        processes[-1].die()
        return processes[-1]

    monkeypatch.setattr("spa_core.runtime.llama.subprocess.Popen", die_while_loading)
    server.start(settings)
    wait("error")
    assert not server.restart_if_dead(server.generation)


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
