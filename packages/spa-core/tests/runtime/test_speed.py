"""Hardware-aware performance (ADR-0033): devices, the server command line, the speed test
and setups sized for the runtimes on this computer. No llama-server runs here."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.config import ModelSettings
from spa_core.runtime import benchmark, devices, llama, profiles, setup
from spa_core.runtime.benchmark import Candidate, Result
from spa_core.runtime.devices import Device, best_gpu, parse
from spa_core.runtime.gguf import GgufError, GgufInfo
from spa_core.runtime.hardware import Hardware
from spa_core.runtime.llama import server_args, server_env
from spa_core.runtime.sizing import MIB

GIB = 1024 * MIB
LISTING = """\
ggml_vulkan: Found 2 Vulkan devices:
Available devices:
  Vulkan0: Intel(R) UHD Graphics 770 (16226 MiB, 15000 MiB free)
  Vulkan1: NVIDIA GeForce RTX 4060 Laptop GPU (7957 MiB, 7181 MiB free)
"""
QWEN_2B = GgufInfo(
    "qwen35",
    {
        "qwen35.block_count": 24, "qwen35.embedding_length": 2048,
        "qwen35.attention.head_count": 8, "qwen35.attention.head_count_kv": 2,
        "qwen35.attention.key_length": 256, "qwen35.attention.value_length": 256,
        "qwen35.full_attention_interval": 4, "qwen35.ssm.inner_size": 2048,
        "qwen35.ssm.state_size": 128,
    },
    file_size=1_280_835_840,
    layer_bytes={i: 35 * MIB for i in range(24)},
    other_bytes=398 * MIB,
    tensor_bytes={"token_embd.weight": 398 * MIB},
)  # fmt: skip
HW = Hardware(31.7, 24, "RTX 4060", 8.0, False, 16)


def _binary(folder: Path, *, vulkan: bool = False) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "llama-server.exe"
    exe.touch()
    if vulkan:
        (folder / "ggml-vulkan.dll").touch()
    return exe


# ---- devices ---------------------------------------------------------------------------------
def test_devices_are_read_from_llama_servers_own_listing() -> None:
    found = parse(LISTING)
    assert [d.id for d in found] == ["Vulkan0", "Vulkan1"]
    assert found[1].total == 7957 * MIB and found[1].free == 7181 * MIB
    assert found[0].integrated and not found[1].integrated


def test_a_dedicated_gpu_wins_even_with_less_free_memory() -> None:
    igpu, rtx = parse(LISTING)
    assert best_gpu([igpu, rtx]) == rtx
    assert best_gpu([igpu]) == igpu  # alone, the integrated GPU is still a GPU
    assert best_gpu([]) is None
    assert parse("garbage\nVulkan0: no memory figures here") == []


def test_the_device_list_is_asked_once_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []
    monkeypatch.setattr(devices, "list_devices", lambda b: calls.append(b) or parse(LISTING))
    monkeypatch.setattr(devices, "_seen", {})
    exe = Path("x/llama-server.exe")
    assert devices.cached_devices(exe) == devices.cached_devices(exe)
    assert len(calls) == 1


# ---- settings and the command line -----------------------------------------------------------
def test_device_and_cache_type_are_validated() -> None:
    assert ModelSettings(device="Vulkan1", cache_type="q8_0").device == "Vulkan1"
    bad = ModelSettings(device="Vulkan1 --rpc evil", cache_type="q2_K")
    assert bad.device == "" and bad.cache_type == "f16"


def test_server_args_follow_the_backend(tmp_path: Path) -> None:
    m = ModelSettings(alias="m", gguf_path=str(tmp_path / "m.gguf"), gpu_layers=25,
                      device="Vulkan1", cache_type="q8_0", threads=16)  # fmt: skip
    vulkan = server_args(_binary(tmp_path / "vk", vulkan=True), m, 8080)
    assert vulkan[vulkan.index("--device") + 1] == "Vulkan1"
    assert vulkan[vulkan.index("-fa") + 1] == "off"  # Flash Attention changed answers on Vulkan
    assert "-ctk" not in vulkan  # a quantized cache needs Flash Attention
    assert vulkan[vulkan.index("--parallel") + 1] == "1"
    assert vulkan[vulkan.index("-t") + 1] == "16"
    other = server_args(_binary(tmp_path / "cuda"), m, 8080)
    assert other[other.index("-fa") + 1] == "on" and other[other.index("-ctk") + 1] == "q8_0"
    plain = dataclasses.replace(m, device="", cache_type="f16")
    plain_args = server_args(_binary(tmp_path / "cuda"), plain, 1)
    assert "--device" not in plain_args and "-fa" not in plain_args


@pytest.mark.parametrize(
    ("projector", "vulkan", "capped"),
    [("qwen3vl_merger", True, True), ("qwen3vl_merger", False, False), ("gemma4v", True, False)],
)
def test_screenshots_stay_small_enough_for_the_graphics_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projector: str, vulkan: bool, capped: bool
) -> None:
    """2026-12-12: past about 900 tokens one screenshot took 19 s instead of 0.7 s on Vulkan."""
    seen = tmp_path / "p.gguf"
    seen.write_bytes(b"x")
    monkeypatch.setattr(
        llama, "read_gguf", lambda p: GgufInfo("clip", {"clip.projector_type": projector}, 0)
    )
    m = ModelSettings(alias="m", gguf_path=str(tmp_path / "m.gguf"), vision={"m": True},
                      projectors={"m": str(seen)})  # fmt: skip
    args = server_args(_binary(tmp_path / "bin", vulkan=vulkan), m, 1)
    assert "--mmproj" in args
    assert ("--image-max-tokens" in args) is capped


# ---- old prompts kept in memory (ADR-0074) ---------------------------------------------------
def _limits(env: dict[str, str]) -> tuple[int, int]:
    return int(env["LLAMA_ARG_CACHE_RAM"]), int(env["LLAMA_ARG_CTX_CHECKPOINTS"])


def test_llama_server_gets_a_limit_that_fits_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-22: left alone, llama-server kept 8 GB of old prompts, on any computer."""
    model = tmp_path / "m.gguf"
    model.touch()
    monkeypatch.setattr(llama, "read_gguf", lambda p: QWEN_2B)
    gpu, cpu = _binary(tmp_path / "vk", vulkan=True), _binary(tmp_path / "cpu")
    m = ModelSettings(alias="m", gguf_path=str(model), context=262144)
    rooms = {}
    for ram in (8, 16, 32):
        monkeypatch.setattr(llama, "total_ram", lambda ram=ram: ram * GIB)
        rooms[ram], checkpoints = _limits(server_env(gpu, m, "key"))
        assert 0 < rooms[ram] <= ram * 1024 // 16 and 0 < checkpoints < 32
        # On the processor the model itself is in system memory, so less is left.
        assert 0 < _limits(server_env(cpu, m, "key"))[0] <= rooms[ram]
    assert rooms[8] < rooms[16] <= rooms[32]


@pytest.mark.parametrize("failure", [OSError("gone"), GgufError("not a model")])
def test_an_unreadable_model_file_still_gets_a_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fails(path: Path) -> GgufInfo:
        raise failure

    monkeypatch.setattr(llama, "read_gguf", fails)
    monkeypatch.setattr(llama, "total_ram", lambda: 0)
    m = ModelSettings(alias="m", gguf_path=str(tmp_path / "m.gguf"))
    room, checkpoints = _limits(server_env(_binary(tmp_path / "cpu"), m, "key"))
    assert 0 < room <= 1024 and checkpoints > 0
    monkeypatch.setattr(llama, "read_gguf", lambda p: GgufInfo("clip", {}, 1))  # a vision file
    assert _limits(server_env(_binary(tmp_path / "cpu"), m, "key"))[0] == room


def test_the_limits_are_variables_and_the_users_own_win(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older llama-server the user chose stops at a flag it does not know. It ignores a
    variable. Someone who set llama.cpp's own variable for this computer keeps that value."""
    binary = _binary(tmp_path / "cpu")
    m = ModelSettings(alias="m", gguf_path=str(tmp_path / "m.gguf"))
    monkeypatch.delenv("LLAMA_ARG_CACHE_RAM", raising=False)
    monkeypatch.setenv("LLAMA_API_KEY", "not this one")
    env = server_env(binary, m, "key")
    assert env["LLAMA_API_KEY"] == "key" and "LLAMA_ARG_CACHE_RAM" in env
    line = " ".join(server_args(binary, m, 1))
    assert "--cache-ram" not in line and "--ctx-checkpoints" not in line
    monkeypatch.setenv("LLAMA_ARG_CACHE_RAM", "300")
    assert server_env(binary, m, "key")["LLAMA_ARG_CACHE_RAM"] == "300"


# ---- the speed test --------------------------------------------------------------------------
def _result(label: str, prompt: float, generate: float, ok: bool = True) -> Result:
    return Result(label, "x", "", 0, "f16", 16, prompt, generate, ok)


def test_generation_speed_decides_and_reading_breaks_a_close_tie() -> None:
    cpu, vulkan, cuda = _result("CPU", 138, 16), _result("GPU", 554, 55), _result("Own", 1366, 64)
    assert benchmark.best([cpu, vulkan, cuda]) == cuda
    close = _result("Own", 2000, 55)  # within 10% of the fastest writer, and reads faster
    assert benchmark.best([cpu, _result("GPU", 400, 60), close]) == close
    assert benchmark.best([cpu, _result("GPU", 999, 99, ok=False)]) == cpu
    assert benchmark.best([_result("GPU", 1, 1, ok=False)]) is None


def test_candidates_cover_cpu_and_the_best_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cpu, vk = _binary(tmp_path / "cpu"), _binary(tmp_path / "vk", vulkan=True)
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(cpu))
    monkeypatch.setenv("SPA_BUNDLED_LLAMA_VULKAN", str(vk))
    monkeypatch.setattr(benchmark, "read_gguf", lambda p: QWEN_2B)
    monkeypatch.setattr(benchmark, "list_devices", lambda b: parse(LISTING))
    m = ModelSettings(alias="qwen3.5-2b", gguf_path=str(tmp_path / "m.gguf"), context=16384)
    found = benchmark.candidates(m, tmp_path, HW)
    assert [c.label for c in found] == ["CPU", "GPU · RTX 4060 Laptop GPU"]
    on_cpu, on_gpu = (c.settings for c in found)
    assert on_cpu.gpu_layers == 0 and on_cpu.threads == 16 and on_cpu.device == ""
    assert on_gpu.device == "Vulkan1" and on_gpu.gpu_layers == 25 and on_gpu.cache_type == "f16"
    assert Path(on_gpu.llama_server) == vk.absolute()
    # A model file SPA cannot read is not measured at all.
    monkeypatch.setattr(benchmark, "read_gguf", lambda p: (_ for _ in ()).throw(OSError("no")))
    assert benchmark.candidates(m, tmp_path, HW) == []


def test_a_vulkan_build_downloaded_earlier_is_still_spas_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An older install downloaded it and saved its path; the installer now carries one too.
    cpu, bundled = _binary(tmp_path / "cpu"), _binary(tmp_path / "vk", vulkan=True)
    downloaded = _binary(setup.vulkan_folder(tmp_path), vulkan=True)
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(cpu))
    monkeypatch.setenv("SPA_BUNDLED_LLAMA_VULKAN", str(bundled))
    monkeypatch.setattr(benchmark, "read_gguf", lambda p: QWEN_2B)
    monkeypatch.setattr(benchmark, "list_devices", lambda b: parse(LISTING))
    m = ModelSettings(
        alias="qwen3.5-2b", gguf_path=str(tmp_path / "m.gguf"), llama_server=str(downloaded)
    )
    found = benchmark.candidates(m, tmp_path, HW)
    assert [c.label for c in found] == ["CPU", "GPU · RTX 4060 Laptop GPU"]
    assert Path(found[1].settings.llama_server) == bundled.absolute()


def test_the_cpu_winner_uses_spas_own_runtime(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(_binary(tmp_path / "cpu")))
    won = Result("CPU", "elsewhere", "", 0, "f16", 16, 100, 20, True)
    assert benchmark.settings_for(won, tmp_path)["llama_server"] == ""
    gpu = Result("GPU · X", "vk.exe", "Vulkan1", 25, "f16", 16, 500, 50, True)
    assert benchmark.settings_for(gpu, tmp_path) == {
        "llama_server": "vk.exe", "device": "Vulkan1", "gpu_layers": 25, "cache_type": "f16",
        "threads": 16,
    }  # fmt: skip


def test_the_fingerprint_follows_the_model_and_the_computer(tmp_path: Path) -> None:
    m = ModelSettings(gguf_path=str(tmp_path / "m.gguf"), context=16384)
    same = benchmark.fingerprint(HW, m, None)
    assert same == benchmark.fingerprint(HW, m, None)
    assert same != benchmark.fingerprint(HW, dataclasses.replace(m, context=8192), None)
    assert same != benchmark.fingerprint(dataclasses.replace(HW, gpu_name="Other"), m, None)
    assert same != benchmark.fingerprint(HW, m, Path("vk/llama-server.exe"))


def test_measuring_keeps_the_results_and_uses_the_fastest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.app import Application
    from spa_core.config import Settings

    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    app = Application(tmp_path)
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"x")
    data = app.settings.to_dict()
    data["model"].update(gguf_path=str(gguf), alias="qwen3.5-2b")
    app.settings = Settings.from_dict(data)
    m = app.settings.model
    gpu = dataclasses.replace(m, llama_server="vk.exe", device="Vulkan1", gpu_layers=25)
    found = [Candidate("CPU", dataclasses.replace(m, threads=16)), Candidate("GPU · X", gpu)]
    speeds = {"CPU": (138.0, 16.0), "GPU · X": (554.0, 55.0)}

    def fake_measure(c: Candidate, log: Path, **_: Any) -> Result:
        s = c.settings
        r = Result(c.label, s.llama_server, s.device, s.gpu_layers, s.cache_type, s.threads)
        r.prompt_tps, r.generate_tps = speeds[c.label]
        r.ok = True
        return r

    events: list[tuple[str, dict[str, Any]]] = []
    started: list[ModelSettings] = []
    monkeypatch.setattr(benchmark, "candidates", lambda *a: found)
    monkeypatch.setattr(benchmark, "measure", fake_measure)
    monkeypatch.setattr(app.server, "emit", lambda method, p: events.append((method, p)))
    monkeypatch.setattr(app.model, "start", started.append)
    app._measure(m)

    stored = json.loads((tmp_path / "performance.json").read_text(encoding="utf-8"))
    assert stored["chosen"] == "GPU · X" and len(stored["results"]) == 2
    assert app.settings.model.device == "Vulkan1" and app.settings.model.gpu_layers == 25
    assert started and started[-1].device == "Vulkan1"  # the model runs again, on the GPU
    assert app.measure_status == {"state": "done", "chosen": "GPU · X"}
    assert ("model.measure_changed", {"state": "done", "chosen": "GPU · X"}) in events
    assert app.performance()["stale"] is False  # applying the winner is not a change


def test_a_skipped_measurement_changes_nothing(tmp_path: Path, monkeypatch) -> None:
    from spa_core.app import Application

    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    app = Application(tmp_path)
    m = app.settings.model
    before = m.server_config()
    started: list[ModelSettings] = []
    monkeypatch.setattr(benchmark, "candidates", lambda *a: [Candidate("CPU", m)])
    monkeypatch.setattr(app.model, "start", started.append)
    app.cancel_measure()
    app._measure(m)
    assert app.measure_status["state"] == "skipped"
    assert not (tmp_path / "performance.json").exists()
    assert app.settings.model.server_config() == before
    assert len(started) == 1  # the model it stopped starts again


# ---- setups sized for this computer ----------------------------------------------------------
def test_setups_are_sized_from_the_model_file(tmp_path: Path, monkeypatch) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "Qwen3.5-2B-Q4_K_M.gguf").write_bytes(b"x")
    vk = _binary(tmp_path / "vk", vulkan=True)
    monkeypatch.setenv("SPA_BUNDLED_LLAMA_VULKAN", str(vk))
    monkeypatch.setenv("SPA_BUNDLED_LLAMA", str(_binary(tmp_path / "cpu")))
    monkeypatch.setattr(profiles, "read_gguf", lambda p: QWEN_2B)
    small = [Device("Vulkan1", "RTX", 4 * GIB, int(2.2 * GIB), False)]
    monkeypatch.setattr(profiles, "cached_devices", lambda b: small)
    monkeypatch.setattr(profiles, "sys", SimpleNamespace(platform="win32"))
    qwen2b, qwen9b = profiles.CATALOG[0], profiles.CATALOG[2]
    path = models / qwen2b.file
    current = ModelSettings(gguf_path=str(path))
    light = profiles.setup_for(qwen2b, path, 8192, HW, current, tmp_path)
    assert light.alias == "qwen3.5-2b" and light.device == "Vulkan1"
    assert 0 < light.gpu_layers < light.layers_total == 25  # partly on a small GPU
    assert Path(light.llama_server) == vk.absolute()
    # The user's own GPU build (CUDA here) stays, sized with the devices it reports.
    cuda = _binary(tmp_path / "cuda")
    (cuda.parent / "ggml-cuda.dll").touch()
    mine = dataclasses.replace(current, llama_server=str(cuda))
    own = profiles.setup_for(qwen2b, path, 8192, HW, mine, tmp_path)
    assert own.llama_server == str(cuda) and own.device == "Vulkan1" and own.gpu_layers > 0
    # Without a GPU-capable runtime a model runs on the CPU, whatever the GPU could hold.
    monkeypatch.delenv("SPA_BUNDLED_LLAMA_VULKAN")
    big = profiles.setup_for(qwen9b, None, 16384, HW, current, tmp_path)
    assert big.gpu_layers == 0 and big.device == ""
