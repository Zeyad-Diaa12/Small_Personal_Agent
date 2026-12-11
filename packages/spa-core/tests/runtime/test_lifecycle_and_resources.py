"""Exercise standby, inference priority, and telemetry without a real model server."""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from spa_core.config import ModelSettings
from spa_core.integrations import win32_system
from spa_core.runtime import lifecycle, resources
from spa_core.runtime import llama as llama_module
from spa_core.runtime.lifecycle import (
    P0_INTERACTIVE,
    P1_PROACTIVE,
    P2_LEARNING,
    InferenceArbiter,
    LeasedBackend,
    ModelLifecycle,
)
from spa_core.runtime.llama import LlamaServer
from spa_model import BackendError, GenerationConfig


class FakeModel:
    def __init__(self) -> None:
        self.status = {"state": "ready"}
        self.pid: int | None = 42
        self.unloads: list[str] = []
        self.warm_calls = 0

    def unload(self, reason: str = "idle") -> None:
        self.unloads.append(reason)
        self.status["state"] = "standby"
        self.pid = None

    def ensure_warm(
        self, timeout_s: float = 60.0, cancelled: Callable[[], bool] | None = None
    ) -> bool:
        self.warm_calls += 1
        self.status["state"] = "ready"
        self.pid = 42
        return True


def test_interactive_lease_preempts_cooperatively_and_gets_next_slot() -> None:
    arbiter = InferenceArbiter()
    seen: list[int] = []

    def acquire(priority: int) -> None:
        with arbiter.acquire(priority, timeout_s=2) as lease:
            assert lease is not None
            seen.append(priority)

    with arbiter.acquire(P1_PROACTIVE) as current:
        assert current is not None
        learning = threading.Thread(target=acquire, args=(P2_LEARNING,))
        interactive = threading.Thread(target=acquire, args=(P0_INTERACTIVE,))
        learning.start()
        interactive.start()
        assert current.preempt_event.wait(2)
        assert arbiter.active_leases == 1 and seen == []
    learning.join(2)
    interactive.join(2)
    assert seen == [P0_INTERACTIVE, P2_LEARNING] and arbiter.active_leases == 0


def test_idle_unload_respects_approval_holds_and_warms_for_interactive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [200.0]
    monkeypatch.setattr(lifecycle, "time", SimpleNamespace(monotonic=lambda: now[0]))
    model = FakeModel()
    manager = ModelLifecycle(model, idle_unload_minutes=1)
    with manager.arbiter.hold(), manager.arbiter.hold():
        now[0] += 65.0
        assert manager.arbiter.active_leases == 2
        assert not manager.check_idle()
    assert not manager.check_idle()
    now[0] += 65.0
    assert manager.check_idle() and model.unloads == ["idle"]
    with manager.arbiter.acquire(P1_PROACTIVE) as lease:
        assert lease is not None and not lease.ready and model.status["state"] == "standby"
    with manager.arbiter.acquire(P0_INTERACTIVE) as lease:
        assert lease is not None and lease.ready and model.status["state"] == "ready"
    assert model.warm_calls == 1


def test_background_work_never_slips_between_a_held_tasks_steps() -> None:
    arbiter = InferenceArbiter()
    with arbiter.hold():
        # Between two steps of a user task: no owner, but the task holds the model.
        with arbiter.acquire(P1_PROACTIVE, timeout_s=0) as lease:
            assert lease is None
        with arbiter.acquire(P2_LEARNING, timeout_s=0) as lease:
            assert lease is None
        with arbiter.acquire(P0_INTERACTIVE, timeout_s=0) as lease:
            assert lease is not None
    with arbiter.acquire(P1_PROACTIVE, timeout_s=0) as lease:
        assert lease is not None


def test_a_queued_background_request_runs_once_the_task_lets_go() -> None:
    arbiter = InferenceArbiter()
    granted = threading.Event()

    def proactive() -> None:
        with arbiter.acquire(P1_PROACTIVE, timeout_s=2) as lease:
            if lease is not None:
                granted.set()

    with arbiter.hold():
        worker = threading.Thread(target=proactive)
        worker.start()
        assert not granted.wait(0.2)
    worker.join(2)
    assert granted.is_set()


def test_speculative_warm_starts_the_load_without_keeping_the_slot() -> None:
    seen: list[float] = []

    def warm_up(timeout_s: float, cancelled: Callable[[], bool] | None) -> bool:
        seen.append(timeout_s)
        return False

    arbiter = InferenceArbiter(warm_up)
    manager = ModelLifecycle(FakeModel())
    manager.arbiter = arbiter
    assert not manager.warm()
    assert seen == [0.0] and arbiter.active_leases == 0


class SlowWake:
    """llama-server state that a test moves by hand: it stays "warming" until told."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.llama = LlamaServer(tmp_path, lambda _: None)
        self.launches = 0

        def fake_launch(settings: ModelSettings, *, warming: bool = False) -> None:
            self.launches += 1
            self.llama._generation += 1
            self.llama._set("warming", settings.alias, "Loading the model")

        monkeypatch.setattr(self.llama, "_launch", fake_launch)
        with self.llama._lock:
            self.llama._settings = ModelSettings(alias="model")
            self.llama._set("standby", "model", reason="idle")

    def finish(self) -> None:
        with self.llama._lock:
            self.llama._set("ready", "model")


def test_waking_waits_past_a_minute_for_a_slow_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wake = SlowWake(tmp_path, monkeypatch)
    assert llama_module.WARM_WAIT_S >= 2 * llama_module.LOAD_DEADLINE_S
    result: list[bool] = []
    worker = threading.Thread(target=lambda: result.append(wake.llama.ensure_warm(5)))
    worker.start()
    time.sleep(0.4)  # longer than one wait slice: the wait goes on while loading
    assert worker.is_alive() and wake.launches == 1
    wake.finish()
    worker.join(2)
    assert result == [True]


def test_stop_ends_the_wait_for_a_waking_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wake = SlowWake(tmp_path, monkeypatch)
    stop = threading.Event()
    result: list[bool] = []
    worker = threading.Thread(
        target=lambda: result.append(wake.llama.ensure_warm(30, cancelled=stop.is_set))
    )
    worker.start()
    time.sleep(0.1)
    started = time.monotonic()
    stop.set()
    worker.join(2)
    assert result == [False] and time.monotonic() - started < 1.0
    assert wake.llama.status["state"] == "warming"  # loading itself goes on


def test_leased_backend_reports_a_stop_during_wake_as_stopped() -> None:
    stop = threading.Event()

    def warm_up(timeout_s: float, cancelled: Callable[[], bool] | None) -> bool:
        stop.set()  # the user presses Stop while the model wakes
        assert cancelled is not None and cancelled()
        return False

    backend = LeasedBackend(lambda: None, InferenceArbiter(warm_up), cancelled=stop.is_set)
    with pytest.raises(BackendError, match="Stopped"):
        backend.generate([], [], GenerationConfig())


def test_managed_llama_server_reuses_settings_after_standby(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    emitted: list[dict[str, object]] = []
    llama = LlamaServer(tmp_path, emitted.append)
    launches: list[ModelSettings] = []
    process = Mock(pid=42)
    process.poll.return_value = None

    def fake_start(settings: ModelSettings, generation: int, old: object) -> None:
        launches.append(settings)
        llama._proc = process
        llama._publish(generation, "ready", settings.alias, "")

    monkeypatch.setattr(llama, "_start", fake_start)
    settings = ModelSettings(alias="model")
    llama.start(settings)
    assert llama.ensure_warm(2) and llama.pid == 42
    settings.alias = "changed-caller-copy"
    llama.unload("idle")
    assert llama.status["state"] == "standby" and llama.status["reason"] == "idle"
    assert llama.pid is None and process.terminate.call_count == 1
    assert llama.ensure_warm(2) and llama.ensure_warm(2)
    assert [launch.alias for launch in launches] == ["model", "model"]
    states = [status["state"] for status in emitted]
    assert states == ["starting", "ready", "standby", "warming", "ready"]


def test_external_llama_server_is_unchanged_by_unload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llama = LlamaServer(tmp_path, lambda _: None)

    def fake_connect(settings: ModelSettings, generation: int, base_url: str) -> None:
        assert base_url == "http://127.0.0.1:3000/v1"
        llama._publish(generation, "ready", settings.alias, "")

    monkeypatch.setattr(llama, "_connect", fake_connect)
    llama.start(ModelSettings(external_url="http://127.0.0.1:3000/v1"))
    assert llama.ensure_warm(2)
    llama.unload("idle")
    assert llama.pid is None and llama.status["state"] == "ready"


def test_resource_snapshot_caches_gpu_sample_on_demand(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [200.0]
    monkeypatch.setattr(resources, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(resources, "_gpu_cache", None)
    mib = 1024**2
    monkeypatch.setattr(resources, "_rss", lambda pid: (80 if pid == 42 else 40) * mib)
    gpu = Mock(return_value=(2 * mib, 4 * mib))
    monkeypatch.setattr(resources, "_probe_vram", gpu)
    model = FakeModel()
    assert resources.resource_snapshot(model) == {
        "core_mb": 40, "llama_mb": 80, "total_mb": 120,
        "vram_used_mb": 2, "vram_total_mb": 4, "model_state": "ready",
    }  # fmt: skip
    now[0] += 2.9
    model.unload()
    assert resources.resource_snapshot(model)["llama_mb"] == 0
    assert gpu.call_count == 1
    now[0] += 0.2
    assert resources.resource_snapshot(model)["model_state"] == "standby"
    assert gpu.call_count == 2


def test_win32_system_probes_decode_power_and_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    def power(pointer: Any) -> bool:
        status = ctypes.cast(pointer, ctypes.POINTER(win32_system._SystemPowerStatus)).contents
        status.ac_line_status = 0
        status.system_status_flag = 1
        status.battery_life_percent = 42
        return True

    def focus(pointer: Any) -> int:
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int)).contents.value = 3
        return 0

    monkeypatch.setattr(win32_system, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        ctypes, "windll", SimpleNamespace(
            kernel32=SimpleNamespace(GetSystemPowerStatus=power),
            shell32=SimpleNamespace(SHQueryUserNotificationState=focus),
        ), raising=False,
    )  # fmt: skip
    assert win32_system.power_status() == win32_system.PowerStatus(True, True, 42)
    assert win32_system.user_focus_busy() == win32_system.FocusState(True, "fullscreen")
    monkeypatch.setattr(win32_system, "sys", SimpleNamespace(platform="linux"))
    assert win32_system.power_status() == win32_system.PowerStatus()
    assert win32_system.user_focus_busy() == win32_system.FocusState()
