"""Model setups for this computer: Light, Balanced and High, picked from the hardware."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from spa_core.runtime.hardware import Hardware, detect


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
