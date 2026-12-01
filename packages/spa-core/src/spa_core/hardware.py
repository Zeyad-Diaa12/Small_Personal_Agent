"""What this computer can run, and three ready-made model setups for it (ADR-0003 tiers).

The settings screen shows the detected hardware and offers Light, Balanced and High setups,
like choosing an effort level: Light is fastest and uses the least memory, High gives the best
answers the machine can hold, Balanced is the recommended middle. Detection is local only: it
reads memory and CPU counts and, when present, asks ``nvidia-smi`` for the GPU.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

GB = 1024**3


@dataclass(frozen=True)
class Model:
    alias: str
    file: str
    family: str  # "qwen" (best at tasks) or "gemma" (most careful), Q-002 keeps both
    size_gb: float  # file size, about what the weights take in memory
    rank: int  # 1 small, 2 medium, 3 large


CATALOG = (
    Model("qwen3.5-2b", "Qwen3.5-2B-Q4_K_M.gguf", "qwen", 1.3, 1),
    Model("qwen3.5-4b", "Qwen3.5-4B-Q4_K_M.gguf", "qwen", 2.7, 2),
    Model("qwen3.5-9b", "Qwen3.5-9B-Q4_K_M.gguf", "qwen", 5.7, 3),
    Model("gemma-4-e2b", "gemma-4-E2B-it-Q4_0.gguf", "gemma", 2.8, 1),
    Model("gemma-4-e4b", "gemma-4-E4B-it-Q4_0.gguf", "gemma", 4.6, 2),
)


@dataclass(frozen=True)
class Hardware:
    ram_gb: float
    cpu_threads: int
    gpu_name: str | None
    vram_gb: float  # dedicated GPU memory, or unified memory on Apple Silicon
    unified: bool

    @property
    def tier(self) -> str:
        if self.vram_gb >= 12 or self.ram_gb >= 31:
            return "T3"
        if self.vram_gb >= 4 or self.ram_gb >= 15:
            return "T2"
        return "T1"


def _ram_bytes() -> int:
    if sys.platform == "win32":

        class Status(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("avail", ctypes.c_ulonglong),
                ("total_page", ctypes.c_ulonglong),
                ("avail_page", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong),
                ("avail_virtual", ctypes.c_ulonglong),
                ("avail_ext", ctypes.c_ulonglong),
            ]

        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return int(status.total)
        return 0
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 0


def _nvidia() -> tuple[str, float] | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - fixed arguments, program found on PATH
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
            creationflags=0x0800_0000 if sys.platform == "win32" else 0,
        ).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    best: tuple[str, float] | None = None
    for line in out.splitlines():
        name, _, mib = line.rpartition(",")
        try:
            gb = float(mib) / 1024
        except ValueError:
            continue
        if best is None or gb > best[1]:
            best = (name.strip(), gb)
    return best


def detect() -> Hardware:
    ram = _ram_bytes() / GB
    threads = os.cpu_count() or 4
    if sys.platform == "darwin" and platform.machine() == "arm64":
        # Apple Silicon shares memory with the GPU; about two thirds is usable for a model.
        return Hardware(round(ram, 1), threads, "Apple Silicon", round(ram * 0.66, 1), True)
    gpu = _nvidia()
    name, vram = gpu if gpu else (None, 0.0)
    return Hardware(round(ram, 1), threads, name, round(vram, 1), False)


# ---- the three setups ---------------------------------------------------------------------
@dataclass(frozen=True)
class Profile:
    id: str  # light | balanced | high
    label: str
    alias: str
    file: str
    gpu_layers: int
    context: int
    threads: int | None
    max_tokens: int
    reasoning: bool
    summary: str
    recommended: bool = False
    available: bool = False  # the model file is already on this computer


def _need(m: Model, context: int) -> float:
    """GB a model takes: weights, about 0.05 GB per 1k tokens of context (KV cache), and
    0.8 GB of buffers."""
    return m.size_gb + context / 1024 * 0.05 + 0.8


def _gpu_ok(m: Model, hw: Hardware, context: int, share: float = 1.0) -> bool:
    return hw.vram_gb > 0 and _need(m, context) <= hw.vram_gb * share


def _cpu_ok(m: Model, hw: Hardware, context: int) -> bool:
    # On the CPU the model shares memory with everything else: keep half the RAM free.
    return _need(m, context) <= hw.ram_gb * 0.5


LABELS = {
    "light": ("Light", "Fastest and lightest. Good for quick questions and simple tasks."),
    "balanced": ("Balanced", "The best mix of speed and quality for this computer."),
    "high": ("High", "The strongest setup this computer can hold. Slower, better answers."),
}


def _pick(pid: str, models: list[Model], hw: Hardware) -> tuple[Model, int, int]:
    """(model, gpu layers, context) for one setup. Prefers the GPU: a model that only fits on
    the CPU is chosen only when no GPU can hold any model."""
    big_first = sorted(models, key=lambda m: -m.rank)
    if pid == "light":
        m = min(models, key=lambda m: m.rank)
        return m, (99 if _gpu_ok(m, hw, 8192) else 0), 8192
    if pid == "balanced":
        for m in big_first:  # leave room on the GPU, so the computer stays responsive
            if _gpu_ok(m, hw, 16384, share=0.6) or (m.rank == 1 and _gpu_ok(m, hw, 16384)):
                return m, 99, 16384
        cap = 2 if hw.ram_gb >= 15 else 1
        for m in big_first:
            if m.rank <= cap and _cpu_ok(m, hw, 8192):
                return m, 0, 8192
        return models[0], 0, 4096
    for m in big_first:  # high: the biggest model first, then the longest context
        for context in (32768, 16384):
            if _gpu_ok(m, hw, context):
                return m, 99, context
    for m in big_first:
        if _cpu_ok(m, hw, 16384):
            return m, 0, 16384
    return models[0], 0, 8192


def profiles(hw: Hardware, family: str = "qwen", models_dir: Path | None = None) -> list[Profile]:
    models = [m for m in CATALOG if m.family == family]
    have = {p.name.lower() for p in models_dir.glob("*.gguf")} if models_dir else set()
    out = []
    for pid, (label, summary) in LABELS.items():
        m, layers, context = _pick(pid, models, hw)
        where = "on the GPU" if layers else "on the CPU"
        out.append(
            Profile(
                id=pid,
                label=label,
                alias=m.alias,
                file=m.file,
                gpu_layers=layers,
                context=context,
                threads=None if layers else max(2, hw.cpu_threads // 2),
                max_tokens=768 if pid == "light" else 1024,
                reasoning=pid == "high",
                summary=f"{summary} Runs {m.alias} {where}.",
                recommended=pid == "balanced",
                available=m.file.lower() in have,
            )
        )
    return out


def report(family: str, models_dir: Path | None) -> dict[str, Any]:
    hw = detect()
    return {
        "hardware": {**asdict(hw), "tier": hw.tier},
        "family": family,
        "profiles": [asdict(p) for p in profiles(hw, family, models_dir)],
    }
