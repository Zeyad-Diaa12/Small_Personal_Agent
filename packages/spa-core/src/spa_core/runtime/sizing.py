"""How much memory a model takes, from its own GGUF header (ADR-0033).

Checked against llama.cpp b12870's own report on 2026-12-03 (16k context, one sequence):

| Model | KV cache (f16) | Recurrent state |
| --- | --- | --- |
| Qwen 3.5 2B | 192 MiB, 6 attention layers | 19 MiB |
| Qwen 3.5 4B | 512 MiB, 8 attention layers | 50 MiB |
| Gemma 4 E2B | 96 MiB, 3 full-attention layers | none |

The formulas below give those numbers exactly. Compute buffers are estimated (within about
15% of the measured 310 to 590 MiB). llama.cpp keeps 1 GiB of the GPU free on its own and
lowers the offload if needed, so an estimate that is slightly off cannot run out of memory.
"""

from __future__ import annotations

from dataclasses import dataclass

from spa_core.runtime.gguf import GgufError, GgufInfo

MIB = 1 << 20
# Bytes per cached value, relative to f16. q8_0 stores 32 values in 34 bytes.
CACHE_FACTOR = {"f16": 1.0, "q8_0": 34 / 64}
MAX_LAYERS = 1024  # far above any model; a file that claims more is damaged or hostile
GPU_RESERVE = 1024 * MIB  # what llama.cpp leaves free on the GPU by default
CHECKPOINTS = 6
"""Snapshots of the state llama-server may keep per prompt, to go back to an earlier point of it
(ADR-0074). Every step of a task adds two. Its default of 32 took 1.6 GB per prompt on the 4B
model; with 2, the end of SPA's instructions was dropped and every new task read them again."""
SAVED_PROMPTS = 2  # the user's chat and the call that interrupts it (routing, checking, a summary)
RAM_SHARE = 16  # old prompts get at most this fraction of the computer's memory ...
RAM_SHARE_MOST = 8  # ... or this one, if a full chat and a short check would not fit otherwise
CHECK_TOKENS = 2048  # a short check: the longest that SPA made in the browser suite was 1,340
CACHE_LEAST = 128 * MIB  # below this, only the running chat would ever be kept
CACHE_UNKNOWN = 512 * MIB  # when the model file or the computer's memory cannot be read


@dataclass(frozen=True)
class Shape:
    """What a model is made of, for sizing."""

    layer_bytes: tuple[int, ...]  # weights per layer
    output_bytes: int  # the output head, placed on the GPU with a full offload
    cpu_bytes: int  # embeddings llama.cpp keeps in system memory
    kv_per_token: tuple[int, ...]  # f16 bytes per cached token, per layer (0: no own cache)
    window: tuple[int, ...]  # tokens a sliding-window layer keeps (0: the whole context)
    state_bytes: int  # recurrent state per sequence (Qwen 3.5's linear-attention layers)

    @property
    def layers(self) -> int:
        return len(self.layer_bytes)

    @property
    def weight_bytes(self) -> int:
        return sum(self.layer_bytes)


def _whole(value: object, most: int = 1 << 24) -> int:
    """A size read from the file. A model file is untrusted input: a number that no model has must
    not decide how much SPA allocates."""
    if not isinstance(value, int) or not 0 <= value <= most:
        raise GgufError("The model file has an impossible size in its header.")
    return int(value)


def _per_layer(value: object, n: int, default: int) -> list[int]:
    if isinstance(value, list) and len(value) == n:
        return [_whole(v) for v in value]
    return [_whole(value) if isinstance(value, int) else default] * n


def shape_of(info: GgufInfo) -> Shape:
    """GgufError if the file is not a language model or its numbers make no sense."""

    def number(key: str, default: int = 0) -> int:
        return _whole(info.get(key) or default)

    n = _whole(info.get("block_count", len(info.layer_bytes)) or 0, MAX_LAYERS)
    if n < 1:
        raise GgufError("This file has no model layers, so it is not a language model.")
    layer_bytes = tuple(info.layer_bytes.get(i, 0) for i in range(n))
    embd = number("embedding_length")
    heads = _per_layer(info.get("attention.head_count"), n, 1)
    kv_heads = _per_layer(info.get("attention.head_count_kv"), n, heads[0])
    key = number("attention.key_length", embd // max(1, heads[0]))
    value = number("attention.value_length", key)
    key_swa = number("attention.key_length_swa", key)
    value_swa = number("attention.value_length_swa", value)
    window = number("attention.sliding_window")
    swa = info.get("attention.sliding_window_pattern")
    swa = swa if isinstance(swa, list) and len(swa) == n else [False] * n
    interval = number("full_attention_interval")
    shared = number("attention.shared_kv_layers")

    kv: list[int] = []
    windows: list[int] = []
    state = 0
    for i in range(n):
        if interval and (i + 1) % interval:  # a linear-attention layer: fixed-size state
            state += number("ssm.inner_size") * number("ssm.state_size") * 4
            kv.append(0)
            windows.append(0)
        elif shared and i >= n - shared:  # reuses an earlier layer's cache
            kv.append(0)
            windows.append(0)
        elif swa[i] and window:
            kv.append(kv_heads[i] * (key_swa + value_swa) * 2)
            windows.append(window)
        else:
            kv.append(kv_heads[i] * (key + value) * 2)
            windows.append(0)

    # With tied embeddings the output head reuses token_embd, and the GPU gets its own copy.
    embed = info.tensor_bytes.get("token_embd.weight", 0)
    output = info.tensor_bytes.get("output.weight", embed)
    return Shape(layer_bytes, output, info.other_bytes, tuple(kv), tuple(windows), state)


def kv_bytes(shape: Shape, context: int, cache: str = "f16", layers: range | None = None) -> int:
    """KV cache for ``context`` tokens, over all layers or the given ones."""
    picked = layers if layers is not None else range(shape.layers)
    total = sum(
        shape.kv_per_token[i] * (min(context, shape.window[i]) if shape.window[i] else context)
        for i in picked
    )
    return int(total * CACHE_FACTOR[cache])


def compute_bytes(shape: Shape) -> int:
    """llama.cpp's working buffers (512-token batches): about 18% of the layer weights plus
    180 MiB, from the measurements above."""
    return int(shape.weight_bytes * 0.18) + 180 * MIB


@dataclass(frozen=True)
class Placement:
    gpu_layers: int  # for -ngl: 0 on the CPU; layers + 1 puts the output head there too
    cache: str
    gpu_bytes: int
    ram_bytes: int


def place(
    shape: Shape, context: int, gpu_free: int, *, extra_gpu: int = 0, cache: str | None = None
) -> Placement:
    """How many layers fit on a GPU with ``gpu_free`` bytes free. ``extra_gpu`` is memory the
    model needs there besides itself (a vision projector). Prefers an f16 cache; uses q8_0
    when that fits more layers, never anything smaller."""
    caches = [cache] if cache else ["f16", "q8_0"]
    budget = gpu_free - GPU_RESERVE - extra_gpu - compute_bytes(shape) - shape.state_bytes
    best = cpu_only(shape, context)
    for kind in caches:
        full = shape.weight_bytes + shape.output_bytes + kv_bytes(shape, context, kind)
        if budget >= full:
            return Placement(shape.layers + 1, kind, full, shape.cpu_bytes)
        # Partial: llama.cpp offloads the last layers first; the output head stays behind.
        used, n = 0, 0
        for i in reversed(range(shape.layers)):
            cost = shape.layer_bytes[i] + kv_bytes(shape, context, kind, range(i, i + 1))
            if used + cost > budget:
                break
            used, n = used + cost, n + 1
        option = Placement(n, kind, used, ram_bytes(shape, context, kind, n))
        if option.gpu_layers > best.gpu_layers:
            best = option
    return best


def cpu_only(shape: Shape, context: int) -> Placement:
    return Placement(0, "f16", 0, ram_bytes(shape, context, "f16", 0))


def ram_bytes(shape: Shape, context: int, cache: str, gpu_layers: int) -> int:
    """System memory the model itself takes with this many layers on the GPU."""
    if gpu_layers > shape.layers:
        return shape.cpu_bytes
    rest = range(shape.layers - gpu_layers)
    ram = shape.cpu_bytes + shape.output_bytes + sum(shape.layer_bytes[i] for i in rest)
    ram += kv_bytes(shape, context, cache, rest)
    return ram if gpu_layers else ram + compute_bytes(shape) + shape.state_bytes


def saved_prompt_bytes(
    shape: Shape, context: int, cache: str, checkpoints: int = CHECKPOINTS
) -> int:
    """System memory of one full prompt that llama-server put aside: the cached tokens, the
    recurrent state, and the checkpoints (the parts of the state that cannot be rewound)."""
    fixed = shape.state_bytes + sum(
        int(b * w * CACHE_FACTOR[cache])
        for b, w in zip(shape.kv_per_token, shape.window, strict=True)
    )
    return kv_bytes(shape, context, cache) + shape.state_bytes + checkpoints * fixed


def prompt_cache_bytes(
    shape: Shape | None, context: int, cache: str, *, ram: int, model_ram: int
) -> int:
    """The most system memory for old prompts (ADR-0074), always above zero. Room for the chat
    and one more prompt, within a sixteenth of the computer's memory. If not even the chat and a
    short check fit in that, the chat would be read again after every check, so they may take up to
    an eighth. Never more than what the model leaves of the half that SPA allows itself."""
    if shape is None or ram <= 0:
        return CACHE_UNKNOWN
    chat = saved_prompt_bytes(shape, context, cache)
    check = saved_prompt_bytes(shape, min(context, CHECK_TOKENS), cache, checkpoints=2)
    share = max(ram // RAM_SHARE, min(chat + check, ram // RAM_SHARE_MOST))
    return max(CACHE_LEAST, min(SAVED_PROMPTS * chat, share, ram // 2 - model_ram))
