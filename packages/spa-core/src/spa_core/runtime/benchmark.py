"""Measuring how fast a model runs on this computer (ADR-0033).

Each candidate setup starts its own llama-server, reads a fixed prompt of about 1,000
tokens and writes 128 tokens. The speeds come from llama-server's own ``timings``. Nothing
leaves the computer and nothing is downloaded; the user starts a measurement (or the
first-run setup they confirmed does).
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import http.client
import json
import os
import platform
import secrets
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from spa_core.config import ModelSettings
from spa_core.runtime.devices import Device, best_gpu, list_devices
from spa_core.runtime.gguf import GgufError, read_gguf
from spa_core.runtime.hardware import Hardware
from spa_core.runtime.llama import free_port, server_args, server_env
from spa_core.runtime.profiles import vision_gb
from spa_core.runtime.setup import (
    available_vulkan,
    is_spa_vulkan,
    is_vulkan,
    runtime_folder,
)
from spa_core.runtime.sizing import place, shape_of

MIN_GENERATE = 10.0  # tokens per second below which a setup feels too slow to chat
GENERATE = 128
# A plain, varied text of about 1,000 tokens: the model reads it, then continues it.
_SENTENCES = (
    "The library opens at nine and closes at six on weekdays.",
    "A small team ships a weekly update with fixes and new features.",
    "Rain is expected in the afternoon, so the picnic moves indoors.",
    "The report compares last quarter's numbers with this quarter's.",
    "Remember to water the plants on the balcony every other day.",
    "The train to the city leaves from platform four at half past eight.",
    "She wrote a short note to thank her neighbours for their help.",
    "The recipe needs two eggs, a cup of flour and a pinch of salt.",
)
PROMPT = " ".join(_SENTENCES[i % len(_SENTENCES)] for i in range(80))


@dataclass(frozen=True)
class Candidate:
    label: str  # "CPU", "GPU · <name>", "Your llama-server"
    settings: ModelSettings


@dataclass
class Result:
    label: str
    llama_server: str
    device: str
    gpu_layers: int
    cache_type: str
    threads: int | None
    prompt_tps: float = 0.0
    generate_tps: float = 0.0
    ok: bool = False
    error: str = ""


def _cpu_runtime(folder: Path) -> Path | None:
    bundled = os.environ.get("SPA_BUNDLED_LLAMA", "")
    for path in (bundled, str(runtime_folder(folder) / "llama-server.exe")):
        if path and Path(path).is_file() and not is_vulkan(Path(path)):
            return Path(path).absolute()
    return None


def candidates(m: ModelSettings, folder: Path, hw: Hardware) -> list[Candidate]:
    """Up to three setups worth measuring for the model in ``m``: on the CPU, on the best GPU
    through Vulkan, and with the user's own llama-server if they chose one."""
    try:
        shape = shape_of(read_gguf(Path(m.gguf_path)))
    except (OSError, GgufError):
        return []
    extra = int(vision_gb(m.alias) * 1e9) if m.sees_images() else 0
    out: list[Candidate] = []
    cpu = _cpu_runtime(folder) or (Path(m.llama_server) if m.llama_server else None)
    if cpu and cpu.is_file():
        settings = dataclasses.replace(
            m, llama_server=str(cpu), device="", gpu_layers=0, cache_type="f16",
            threads=hw.threads_for_model,
        )  # fmt: skip
        out.append(Candidate("CPU", settings))

    def on_gpu(binary: Path, label: str, *, f16_only: bool) -> None:
        gpu = best_gpu(list_devices(binary))
        if gpu is None:
            return
        fit = place(shape, m.context, gpu.free, extra_gpu=extra,
                    cache="f16" if f16_only else None)  # fmt: skip
        if fit.gpu_layers == 0:
            return
        settings = dataclasses.replace(
            m, llama_server=str(binary), device=gpu.id, gpu_layers=fit.gpu_layers,
            cache_type=fit.cache, threads=hw.threads_for_model,
        )  # fmt: skip
        out.append(Candidate(f"{label} · {_short(gpu)}", settings))

    vulkan = available_vulkan(folder)
    if vulkan:
        on_gpu(vulkan, "GPU", f16_only=True)
    own = Path(m.llama_server).absolute() if m.llama_server else None
    if own and own.is_file() and own != cpu and not is_spa_vulkan(own, folder):
        on_gpu(own, "Your llama-server", f16_only=is_vulkan(own))
    return out[:3]


def _short(gpu: Device) -> str:
    return gpu.name.replace("NVIDIA ", "").replace("GeForce ", "").replace("(R)", "")[:40]


def measure(
    c: Candidate, log: Path, *, cancelled: Callable[[], bool] = lambda: False,
    timeout: float = 180,
) -> Result:  # fmt: skip
    m = c.settings
    result = Result(c.label, m.llama_server, m.device, m.gpu_layers, m.cache_type, m.threads)
    port, key = free_port(), secrets.token_urlsafe(24)
    args = server_args(Path(m.llama_server), m, port)
    proc: subprocess.Popen[bytes] | None = None
    try:
        with log.open("ab") as out:
            proc = subprocess.Popen(  # noqa: S603 - the bundled or configured llama-server
                args, cwd=Path(m.llama_server).parent, stdout=out, stderr=subprocess.STDOUT,
                env=server_env(Path(m.llama_server), m, key),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
        deadline = time.monotonic() + timeout
        while not _ready(port):
            if cancelled():
                raise TimeoutError("Measuring was stopped.")
            if proc.poll() is not None:
                raise RuntimeError("llama-server stopped while loading the model.")
            if time.monotonic() > deadline:
                raise TimeoutError("The model did not load in time.")
            time.sleep(0.25)
        body = {"prompt": PROMPT, "n_predict": GENERATE, "temperature": 0,
                "cache_prompt": False, "ignore_eos": True}  # fmt: skip
        reply = _post(port, key, "/completion", body, timeout)
        timings = reply.get("timings") or {}
        text = str(reply.get("content", ""))
        printable = sum(ch.isprintable() or ch.isspace() for ch in text) / max(1, len(text))
        if not text.strip() or printable < 0.9:
            raise RuntimeError("The model's output was not readable text.")
        result.prompt_tps = round(float(timings.get("prompt_per_second", 0)), 1)
        result.generate_tps = round(float(timings.get("predicted_per_second", 0)), 1)
        result.ok = result.generate_tps > 0
    except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
        result.error = str(exc) or type(exc).__name__
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return result


def best(results: list[Result]) -> Result | None:
    """The fastest setup that works: generation speed decides; within 10%, the one that reads
    prompts faster wins (long chats and tool results are mostly reading)."""
    good = [r for r in results if r.ok]
    if not good:
        return None
    top = max(r.generate_tps for r in good)
    close = [r for r in good if r.generate_tps >= top * 0.9]
    return max(close, key=lambda r: r.prompt_tps)


def fingerprint(hw: Hardware, m: ModelSettings, gpu_runtime: Path | None) -> str:
    """What a measurement depends on: the computer, the model and its context, and the
    runtimes. A change offers a new measurement; it never starts one by itself."""
    model = Path(m.gguf_path)
    size = model.stat().st_size if model.is_file() else 0
    parts = [
        platform.processor(), str(hw.cpu_cores), str(round(hw.ram_gb)), str(hw.gpu_name),
        str(round(hw.vram_gb)), model.name, str(size), str(m.context), str(m.sees_images()),
        str(gpu_runtime or ""),
    ]  # fmt: skip
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def settings_for(result: Result, folder: Path) -> dict[str, Any]:
    """The model settings a measured setup needs. The CPU setup on SPA's own runtime leaves
    ``llama_server`` empty, which means that runtime."""
    own_cpu = result.label == "CPU" and _cpu_runtime(folder) is not None
    return {
        "llama_server": "" if own_cpu else result.llama_server,
        "device": result.device,
        "gpu_layers": result.gpu_layers,
        "cache_type": result.cache_type,
        "threads": result.threads,
    }


def save(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def load(path: Path) -> dict[str, Any]:
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _ready(port: int) -> bool:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        conn.request("GET", "/health")
        ok = conn.getresponse().status == 200
        conn.close()
        return ok
    except OSError:
        return False


def _post(port: int, key: str, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(
            "POST", path, json.dumps(body),
            {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        )  # fmt: skip
        response = conn.getresponse()
        data = response.read()
        if response.status != 200:
            raise RuntimeError(f"llama-server answered {response.status}.")
        reply = json.loads(data)
        return reply if isinstance(reply, dict) else {}
    finally:
        conn.close()
