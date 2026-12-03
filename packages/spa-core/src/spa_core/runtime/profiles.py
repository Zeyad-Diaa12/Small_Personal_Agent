"""Model setups for this computer: Light, Balanced and High, picked from the hardware."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from spa_core.config.settings import ModelSettings
from spa_core.runtime import setup
from spa_core.runtime.devices import best_gpu, cached_devices
from spa_core.runtime.downloads import FileSpec
from spa_core.runtime.gguf import GgufError, read_gguf
from spa_core.runtime.hardware import Hardware, detect
from spa_core.runtime.sizing import place, shape_of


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

# Each model's vision projector (ADR-0030): what lets it see screenshots. Sizes and SHA-256 as
# published by the repositories the models come from (checked 2026-12-02).
PROJECTORS = {
    "qwen3.5-2b": FileSpec(
        "unsloth/Qwen3.5-2B-GGUF", "mmproj-F16.gguf", 668_227_264,
        "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7",
        "Qwen3.5-2B-mmproj-F16.gguf",
    ),
    "qwen3.5-4b": FileSpec(
        "unsloth/Qwen3.5-4B-GGUF", "mmproj-F16.gguf", 672_423_616,
        "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864",
        "Qwen3.5-4B-mmproj-F16.gguf",
    ),
    "qwen3.5-9b": FileSpec(
        "unsloth/Qwen3.5-9B-GGUF", "mmproj-F16.gguf", 918_166_080,
        "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f",
        "Qwen3.5-9B-mmproj-F16.gguf",
    ),
    "gemma-4-e2b": FileSpec(
        "ggml-org/gemma-4-E2B-it-GGUF", "mmproj-gemma-4-E2B-it-Q8_0.gguf", 557_368_096,
        "042cc2561806cd3b5cb5efb25cab76911e3100c43cc09d854904f921924b1429",
        "mmproj-gemma-4-E2B-it-Q8_0.gguf",
    ),
    "gemma-4-e4b": FileSpec(
        "ggml-org/gemma-4-E4B-it-GGUF", "mmproj-gemma-4-E4B-it-Q8_0.gguf", 559_874_848,
        "9257f21a0f5358204b4a612cff83fad2e56412f4f607f0049331ce60c0cf9d34",
        "mmproj-gemma-4-E4B-it-Q8_0.gguf",
    ),
}  # fmt: skip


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
    memory_gb: float = 0.0  # what the setup takes, vision included when it is on
    vision: bool = False  # vision is on for this model
    vision_gb: float = 0.0  # of memory_gb, what vision takes (or would take, when off)
    # Set by fit_to_runtime (ADR-0033): the runtime and GPU this setup uses on this computer.
    llama_server: str = ""
    device: str = ""
    cache_type: str = "f16"
    layers_total: int = 0  # what a full offload takes (layers + output); 0 when not sized


# A vision projector takes about its file size plus this, in GB. Measured on 2026-12-02 with
# Qwen 3.5 4B at 16k context: the 0.67 GB F16 projector added 0.87 GB on loading and 0.06 GB
# more after encoding images (ADR-0030).
VISION_OVERHEAD_GB = 0.25


def vision_gb(alias: str) -> float:
    """Extra GB a model needs while it can see screenshots (0 if SPA knows no projector)."""
    spec = PROJECTORS.get(alias)
    return round(spec.size / 1e9 + VISION_OVERHEAD_GB, 2) if spec else 0.0


def _need(m: Model, context: int, vision: bool = False) -> float:
    """GB a model takes: weights, about 0.05 GB per 1k tokens of context (KV cache), 0.8 GB of
    buffers, and its vision projector when vision is on."""
    return m.size_gb + context / 1024 * 0.05 + 0.8 + (vision_gb(m.alias) if vision else 0.0)


def _gpu_ok(m: Model, hw: Hardware, context: int, share: float = 1.0, vision: bool = False) -> bool:
    return hw.vram_gb > 0 and _need(m, context, vision) <= hw.vram_gb * share


def _cpu_ok(m: Model, hw: Hardware, context: int, vision: bool = False) -> bool:
    # On the CPU the model shares memory with everything else: keep half the RAM free.
    return _need(m, context, vision) <= hw.ram_gb * 0.5


LABELS = {
    "light": ("Light", "Fastest and lightest. Good for quick questions and simple tasks."),
    "balanced": ("Balanced", "The best mix of speed and quality for this computer."),
    "high": ("High", "The strongest setup this computer can hold. Slower, better answers."),
}


def _pick(
    pid: str, models: list[Model], hw: Hardware, vision: Mapping[str, bool]
) -> tuple[Model, int, int]:
    """(model, gpu layers, context) for one setup. Prefers the GPU: a model that only fits on
    the CPU is chosen only when no GPU can hold any model. A model with vision on needs room
    for its projector too."""
    big_first = sorted(models, key=lambda m: -m.rank)

    def gpu(m: Model, context: int, share: float = 1.0) -> bool:
        return _gpu_ok(m, hw, context, share, vision.get(m.alias, False))

    def cpu(m: Model, context: int) -> bool:
        return _cpu_ok(m, hw, context, vision.get(m.alias, False))

    if pid == "light":
        m = min(models, key=lambda m: m.rank)
        return m, (99 if gpu(m, 8192) else 0), 8192
    if pid == "balanced":
        for m in big_first:  # leave room on the GPU, so the computer stays responsive
            if gpu(m, 16384, share=0.6) or (m.rank == 1 and gpu(m, 16384)):
                return m, 99, 16384
        cap = 2 if hw.ram_gb >= 15 else 1
        for m in big_first:
            if m.rank <= cap and cpu(m, 8192):
                return m, 0, 8192
        return models[0], 0, 4096
    for m in big_first:  # high: the biggest model first, then the longest context
        for context in (32768, 16384):
            if gpu(m, context):
                return m, 99, context
    for m in big_first:
        if cpu(m, 16384):
            return m, 0, 16384
    return models[0], 0, 8192


def profiles(
    hw: Hardware,
    family: str = "qwen",
    models_dir: Path | None = None,
    vision: Mapping[str, bool] | None = None,
) -> list[Profile]:
    """The three setups for this computer; ``vision`` is the user's choice per model."""
    vision = vision or {}
    models = [m for m in CATALOG if m.family == family]
    have = {p.name.lower() for p in models_dir.glob("*.gguf")} if models_dir else set()
    out = []
    for pid, (label, summary) in LABELS.items():
        m, layers, context = _pick(pid, models, hw, vision)
        where = "on the GPU" if layers else "on the CPU"
        sees = vision.get(m.alias, False)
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
                memory_gb=round(_need(m, context, sees), 1),
                vision=sees,
                vision_gb=vision_gb(m.alias),
            )
        )
    return out


def fit_to_runtime(
    found: list[Profile], hw: Hardware, models_dir: Path | None, current: ModelSettings,
    data_folder: Path,
) -> list[Profile]:  # fmt: skip
    """Make each setup true for the runtimes on this computer (ADR-0033). With SPA's Vulkan
    build and the model file at hand, the GPU layers come from the file itself and the GPU's
    memory, partial offload included. Without a GPU-capable runtime a setup runs on the CPU,
    whatever the GPU could hold."""
    vulkan = setup.available_vulkan(data_folder)
    own = Path(current.llama_server).absolute() if current.llama_server else None
    # The user's own llama-server stays; SPA's Vulkan build is only kept by GPU setups.
    keep = "" if own is not None and own == vulkan else current.llama_server
    plain = setup.available_runtime(data_folder, keep)
    gpu_capable = plain is not None and (sys.platform != "win32" or setup.is_gpu_build(plain))
    # Sized for the user's own GPU build when they chose one (a CUDA build, say), else for
    # SPA's Vulkan build.
    own_gpu = plain is not None and plain != vulkan and setup.is_gpu_build(plain)
    runtime = plain if own_gpu else vulkan
    gpu = best_gpu(cached_devices(runtime)) if runtime else None
    out = []
    for p in found:
        cpu = replace(p, llama_server=keep, device="", cache_type="f16", gpu_layers=0,
                      threads=hw.threads_for_model, summary=_where(p, "on the CPU"))  # fmt: skip
        path = models_dir / p.file if models_dir else None
        if runtime is None or path is None or not path.is_file() or gpu is None or gpu.integrated:
            # Not sized: the GPU setup stands only if the runtime in use can reach a GPU.
            out.append(replace(p, llama_server=keep) if p.gpu_layers and gpu_capable else cpu)
            continue
        try:
            shape = shape_of(read_gguf(path))
        except (OSError, GgufError):
            out.append(cpu)
            continue
        # The running model holds part of the GPU it uses; count that memory as available.
        running_here = current.device == gpu.id and current.gpu_layers > 0
        free = max(gpu.free, int(gpu.total * 0.9)) if running_here else gpu.free
        extra = int(vision_gb(p.alias) * 1e9) if p.vision else 0
        f16_only = setup.is_vulkan(runtime)  # Vulkan: no Flash Attention, so no q8_0 cache
        fit = place(shape, p.context, free, extra_gpu=extra, cache="f16" if f16_only else None)
        if fit.gpu_layers == 0:
            out.append(cpu)
            continue
        whole = shape.layers + 1
        where = "on the GPU" if fit.gpu_layers >= whole else "partly on the GPU"
        out.append(
            replace(
                p,
                llama_server=keep if own_gpu else str(runtime),
                device=gpu.id,
                cache_type=fit.cache,
                gpu_layers=fit.gpu_layers,
                layers_total=whole,
                threads=hw.threads_for_model,
                summary=_where(p, where),
            )
        )
    return out


def _where(p: Profile, where: str) -> str:
    return f"{LABELS[p.id][1]} Runs {p.alias} {where}."


def report(
    family: str,
    models_dir: Path | None,
    vision: Mapping[str, bool] | None = None,
    current: ModelSettings | None = None,
    data_folder: Path | None = None,
) -> dict[str, Any]:
    hw = detect()
    found = profiles(hw, family, models_dir, vision)
    if current is not None and data_folder is not None:
        found = fit_to_runtime(found, hw, models_dir, current, data_folder)
    return {
        "hardware": {**asdict(hw), "tier": hw.tier},
        "family": family,
        "profiles": [asdict(p) for p in found],
    }


def vision_report(m: ModelSettings, hw: Hardware | None) -> list[dict[str, Any]]:
    """Each model's vision, for the Model page: on or off, its projector (found, or to
    download), what it costs in memory, and whether this computer can hold it."""
    folder = m.model_folder()
    aliases = [c.alias for c in CATALOG]
    if m.alias not in aliases:
        aliases.append(m.alias)
    rows = []
    for alias in aliases:
        spec = PROJECTORS.get(alias)
        model = next((c for c in CATALOG if c.alias == alias), None)
        found = folder / spec.local if spec and folder else None
        path = m.projectors.get(alias) or (str(found) if found and found.is_file() else "")
        context = m.context if alias == m.alias else 16384
        fits = None
        if hw is not None and model is not None:
            fits = _gpu_ok(model, hw, context, vision=True) or _cpu_ok(model, hw, context, True)
        rows.append(
            {
                "alias": alias,
                "family": model.family if model else "",
                "current": alias == m.alias,
                "on": m.vision.get(alias) is True,
                "file": spec.local if spec else "",
                "size": spec.size if spec else 0,
                "extra_gb": vision_gb(alias),
                "path": path,
                "have": bool(path and Path(path).is_file()),
                "can_download": bool(spec and folder),
                "fits": fits,
            }
        )
    return rows
