"""The models SPA knows, and how each runs on this computer (ADR-0033)."""

from __future__ import annotations

import contextlib
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_core.config.settings import ModelSettings
from spa_core.runtime import setup
from spa_core.runtime.devices import best_gpu, cached_devices
from spa_core.runtime.downloads import FileSpec, part_path
from spa_core.runtime.gguf import GgufError, read_gguf
from spa_core.runtime.hardware import Hardware
from spa_core.runtime.sizing import place, shape_of


@dataclass(frozen=True)
class Model:
    alias: str
    file: str
    family: str  # "qwen" (best at tasks) or "gemma" (most careful), Q-002 keeps both
    size_gb: float  # file size, about what the weights take in memory
    rank: int  # 1 small, 2 medium, 3 large
    label: str = ""  # as the Model page names it
    blurb: str = ""  # what it is good for, in one line
    # Measured effort profile (ADR-0056): whether thinking on a hard step helped this model,
    # per surface ("tools", "screen"); the most thinking tokens one step may spend; and the
    # larger model to step up to. Empty until measured: an unmeasured model never thinks on
    # its own (Auto), only when the user sets effort to Always.
    think_helps: dict[str, bool] = field(default_factory=dict, hash=False, compare=False)
    think_max_tokens: int = 0
    step_up: str | None = None


CATALOG = (
    Model("qwen3.5-2b", "Qwen3.5-2B-Q4_K_M.gguf", "qwen", 1.3, 1, "Qwen 3.5 · 2B",
          "Quick answers and everyday chat. The lightest choice."),
    Model("qwen3.5-4b", "Qwen3.5-4B-Q4_K_M.gguf", "qwen", 2.7, 2, "Qwen 3.5 · 4B",
          "A good all-round assistant for tasks, files and tools."),
    Model("qwen3.5-9b", "Qwen3.5-9B-Q4_K_M.gguf", "qwen", 5.7, 3, "Qwen 3.5 · 9B",
          "The most capable model here. Best with a strong GPU."),
    Model("gemma-4-e2b", "gemma-4-E2B-it-Q4_0.gguf", "gemma", 2.8, 1, "Gemma 4 · E2B",
          "A careful alternative to Qwen for chat and drafting."),
    Model("gemma-4-e4b", "gemma-4-E4B-it-Q4_0.gguf", "gemma", 4.6, 2, "Gemma 4 · E4B",
          "Gemma's larger model, for better answers."),
)  # fmt: skip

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


def effort_of(alias: str) -> dict[str, Any]:
    """The catalog model's measured effort profile as plain data, for the agent's effort ladder
    (ADR-0056); empty values for a model SPA does not know or has not measured."""
    m = next((m for m in CATALOG if m.alias == alias), None)
    if m is None:
        return {"think_helps": {}, "think_max_tokens": 0, "step_up": None}
    return {
        "think_helps": dict(m.think_helps),
        "think_max_tokens": m.think_max_tokens,
        "step_up": m.step_up,
    }


def next_local_model(
    current: ModelSettings, hw: Hardware, data_folder: Path
) -> tuple[Model, Path] | None:
    """Next higher-rank local catalog model that is already installed on disk and fits this
    computer (ADR-0056, ADR-0072). Prefers the same model family; never downloads or uses cloud."""
    in_use = Path(current.gguf_path).name.lower() if current.gguf_path else ""
    active = next(
        (m for m in CATALOG if m.alias == current.alias or (in_use and m.file.lower() == in_use)),
        None,
    )
    if active is None:
        return None
    folders = model_folders(current, data_folder)
    vulkan = setup.available_vulkan(data_folder)
    plain = setup.available_runtime(data_folder, current.llama_server)
    gpu_capable = vulkan is not None or (
        plain is not None and (sys.platform != "win32" or setup.is_gpu_build(plain))
    )
    candidates = sorted(
        (m for m in CATALOG if m.rank > active.rank),
        key=lambda m: (m.family != active.family, m.rank),
    )
    for entry in candidates:
        path = find_file(entry, folders)
        if path is None:
            continue
        sized = setup_for(entry, path, current.context or 16384, hw, current, data_folder)
        if _runs(entry, sized, hw, sees=False, gpu_capable=gpu_capable) != "too_big":
            return entry, path
    return None


# ---- one model's setup on this computer ---------------------------------------------------------
@dataclass(frozen=True)
class Setup:
    """How one model runs here: the runtime, the GPU and how many layers go there (ADR-0033)."""

    alias: str
    file: str
    context: int
    gpu_layers: int  # 99 = all, when not sized from the file
    threads: int | None
    memory_gb: float = 0.0  # what it takes, vision included when it is on
    vision: bool = False
    llama_server: str = ""
    device: str = ""
    cache_type: str = "f16"
    layers_total: int = 0  # what a full offload takes (layers + output); 0 when not sized


# A vision projector takes about its file size plus this, in GB. Measured on 2026-12-02 with
# Qwen 3.5 4B at 16k context: the 0.67 GB F16 projector added 0.87 GB on loading and 0.06 GB
# more after encoding images (ADR-0030).
VISION_OVERHEAD_GB = 0.25
CONTEXTS = (8192, 16384, 32768)  # what "Chat memory" offers


def vision_gb(alias: str) -> float:
    """Extra GB a model needs while it can see screenshots (0 if SPA knows no projector)."""
    spec = PROJECTORS.get(alias)
    return round(spec.size / 1e9 + VISION_OVERHEAD_GB, 2) if spec else 0.0


def _need(m: Model, context: int, vision: bool = False) -> float:
    """GB a model takes: weights, about 0.05 GB per 1k tokens of context (KV cache), 0.8 GB of
    buffers, and its vision projector when vision is on."""
    return m.size_gb + context / 1024 * 0.05 + 0.8 + (vision_gb(m.alias) if vision else 0.0)


def _gpu_ok(m: Model, hw: Hardware, context: int, vision: bool = False) -> bool:
    return hw.vram_gb > 0 and _need(m, context, vision) <= hw.vram_gb


def _cpu_ok(m: Model, hw: Hardware, context: int, vision: bool = False) -> bool:
    # On the CPU the model shares memory with everything else: keep half the RAM free.
    return _need(m, context, vision) <= hw.ram_gb * 0.5


def model_folders(current: ModelSettings, data_folder: Path) -> list[Path]:
    """Where model files are looked for: SPA's own folder, then the current model's."""
    folders = [data_folder / "models"]
    folder = current.model_folder()
    if folder is not None and folder not in folders:
        folders.append(folder)
    return folders


def find_file(m: Model, folders: list[Path]) -> Path | None:
    return next((f / m.file for f in folders if (f / m.file).is_file()), None)


def own_files(alias: str, data_folder: Path) -> list[Path]:
    """What SPA downloaded for a catalog model and is on disk: the model, its vision file and
    downloads that were paused. Never a file in a folder of the user's."""
    models = data_folder / "models"
    saved = [(setup.WEIGHTS[alias], models / setup.WEIGHTS[alias].local)]
    if alias in PROJECTORS:
        saved.append((PROJECTORS[alias], models / "projectors" / PROJECTORS[alias].local))
    paths = [path for spec, dest in saved for path in (dest, part_path(spec, dest))]
    return [path for path in paths if path.is_file() and not path.is_symlink()]


def setup_for(
    m: Model, path: Path | None, context: int, hw: Hardware, current: ModelSettings,
    data_folder: Path,
) -> Setup:  # fmt: skip
    """One model at one context, made true for the runtimes on this computer. With SPA's
    Vulkan build (or the user's own GPU build) and the model file at hand, the GPU layers come
    from the file and the GPU's memory, partial offload included. Without a GPU-capable runtime
    the model runs on the CPU, whatever the GPU could hold."""
    sees = current.vision.get(m.alias, False)
    vulkan = setup.available_vulkan(data_folder)
    own = Path(current.llama_server).absolute() if current.llama_server else None
    # The user's own llama-server stays; SPA's Vulkan build is only kept by GPU setups.
    keep = "" if own is not None and setup.is_spa_vulkan(own, data_folder) else current.llama_server
    plain = setup.available_runtime(data_folder, keep)
    gpu_capable = plain is not None and (sys.platform != "win32" or setup.is_gpu_build(plain))
    own_gpu = plain is not None and plain != vulkan and setup.is_gpu_build(plain)
    runtime = plain if own_gpu else vulkan
    base = Setup(m.alias, m.file, context, 99, hw.threads_for_model,
                 round(_need(m, context, sees), 1), sees, keep)  # fmt: skip
    cpu = replace(base, gpu_layers=0)
    gpu = best_gpu(cached_devices(runtime)) if runtime else None
    if runtime is None or path is None or not path.is_file() or gpu is None or gpu.integrated:
        # Not sized: the GPU stands only if the runtime in use can reach a GPU.
        return base if gpu_capable else cpu
    try:
        shape = shape_of(read_gguf(path))
    except (OSError, GgufError):
        return cpu
    # The running model holds part of the GPU it uses; count that memory as available.
    running_here = current.device == gpu.id and current.gpu_layers > 0
    free = max(gpu.free, int(gpu.total * 0.9)) if running_here else gpu.free
    extra = int(vision_gb(m.alias) * 1e9) if sees else 0
    f16_only = setup.is_vulkan(runtime)  # Vulkan: no Flash Attention, so no q8_0 cache
    fit = place(shape, context, free, extra_gpu=extra, cache="f16" if f16_only else None)
    if fit.gpu_layers == 0:
        return cpu
    return replace(
        base, llama_server=keep if own_gpu else str(runtime), device=gpu.id,
        cache_type=fit.cache, gpu_layers=fit.gpu_layers, layers_total=shape.layers + 1,
    )  # fmt: skip


def _runs(m: Model, sized: Setup | None, hw: Hardware, sees: bool, gpu_capable: bool) -> str:
    """Where the model runs: gpu, partial, cpu or too_big."""
    context = sized.context if sized else 16384
    if sized is not None and sized.layers_total:
        return "gpu" if sized.gpu_layers >= sized.layers_total else "partial"
    if sized is None or sized.gpu_layers:  # not sized from the file: estimate
        if gpu_capable and _gpu_ok(m, hw, context, sees):
            return "gpu"
        if gpu_capable and hw.vram_gb >= 2:
            return "partial"
    return "cpu" if _cpu_ok(m, hw, context, sees) else "too_big"


def _size_on_disk(files: list[Path]) -> int:
    total = 0
    for file in files:
        with contextlib.suppress(OSError):
            total += file.stat().st_size
    return total


def catalog(hw: Hardware, current: ModelSettings, data_folder: Path) -> list[dict[str, Any]]:
    """Every model SPA knows: on this computer or not, where it would run and in how much
    memory, and which one fits best per family. Nothing is downloaded or started here."""
    folders = model_folders(current, data_folder)
    vulkan = setup.available_vulkan(data_folder)
    plain = setup.available_runtime(data_folder, current.llama_server)
    gpu_capable = vulkan is not None or (
        plain is not None and (sys.platform != "win32" or setup.is_gpu_build(plain))
    )
    in_use = Path(current.gguf_path).name.lower() if current.gguf_path else ""
    rows = []
    for m in CATALOG:
        path = find_file(m, folders)
        is_current = m.file.lower() == in_use
        context = current.context if is_current else 16384
        sees = current.vision.get(m.alias, False)
        sized = setup_for(m, path, context, hw, current, data_folder) if path else None
        runs = _runs(m, sized, hw, sees, gpu_capable)
        # The model in use runs as its settings say; a faster setup is offered, not assumed.
        on_cpu_now = is_current and current.gpu_layers == 0
        better = runs if on_cpu_now and runs in ("gpu", "partial") else ""
        rows.append({
            "alias": m.alias, "label": m.label or m.alias, "blurb": m.blurb, "family": m.family,
            "license": "Apache-2.0", "bytes": setup.WEIGHTS[m.alias].size,
            "path": str(path or ""), "on_disk": path is not None, "current": is_current,
            "runs": "cpu" if better else runs, "better": better,
            "gpu_layers": sized.gpu_layers if sized else 0,
            "layers_total": sized.layers_total if sized else 0, "context": context,
            "memory_gb": round(_need(m, context, sees), 1), "vision": sees, "rank": m.rank,
            "recommended": False,
            # What deleting it frees: SPA's own downloads, for a model that is not in use.
            "own_bytes": 0 if is_current else _size_on_disk(own_files(m.alias, data_folder)),
        })  # fmt: skip
    # Best fit per family: the largest model that runs fully on the GPU, else the largest a
    # computer with this much memory runs comfortably on the CPU.
    cap = 2 if hw.ram_gb >= 15 else 1
    for family in {m.family for m in CATALOG}:
        fits = [
            r for r in rows
            if r["family"] == family
            and (r["runs"] == "gpu" or (r["runs"] != "too_big" and r["rank"] <= cap))
        ]  # fmt: skip
        if fits:
            max(fits, key=lambda r: (r["runs"] == "gpu", r["rank"]))["recommended"] = True
    return rows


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
