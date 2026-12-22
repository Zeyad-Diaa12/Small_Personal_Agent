"""Model sizing from the GGUF header (ADR-0033), on shapes like the real models."""

from __future__ import annotations

from dataclasses import replace

import pytest
from spa_core.runtime.gguf import GgufError, GgufInfo
from spa_core.runtime.sizing import (
    CACHE_UNKNOWN,
    CHECKPOINTS,
    GPU_RESERVE,
    MIB,
    cpu_only,
    kv_bytes,
    place,
    prompt_cache_bytes,
    ram_bytes,
    saved_prompt_bytes,
    shape_of,
)

GIB = 1024 * MIB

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

QWEN_4B = GgufInfo(
    "qwen35",
    {
        "qwen35.block_count": 32, "qwen35.embedding_length": 2560,
        "qwen35.attention.head_count": 16, "qwen35.attention.head_count_kv": 4,
        "qwen35.attention.key_length": 256, "qwen35.attention.value_length": 256,
        "qwen35.full_attention_interval": 4, "qwen35.ssm.inner_size": 4096,
        "qwen35.ssm.state_size": 128,
    },
    file_size=2_740_937_888,
    layer_bytes={i: 66 * MIB for i in range(32)},
    other_bytes=497 * MIB,
    tensor_bytes={"token_embd.weight": 497 * MIB},
)  # fmt: skip

GEMMA_E2B = GgufInfo(
    "gemma4",
    {
        "gemma4.block_count": 35, "gemma4.embedding_length": 1536,
        "gemma4.attention.head_count": 8, "gemma4.attention.head_count_kv": 1,
        "gemma4.attention.key_length": 512, "gemma4.attention.value_length": 512,
        "gemma4.attention.key_length_swa": 256, "gemma4.attention.value_length_swa": 256,
        "gemma4.attention.sliding_window": 512, "gemma4.attention.shared_kv_layers": 20,
        "gemma4.attention.sliding_window_pattern": [i % 5 != 4 for i in range(35)],
    },
    file_size=2_841_481_184,
    layer_bytes={i: 29 * MIB for i in range(35)},
    other_bytes=1694 * MIB,
    tensor_bytes={"token_embd.weight": 408 * MIB, "per_layer_token_embd.weight": 1286 * MIB},
)  # fmt: skip


def test_kv_cache_matches_llama_cpp() -> None:
    # llama.cpp b12870 reported 192 MiB (Qwen 3.5 2B) and 96 MiB of full-attention cache
    # (Gemma 4 E2B) at 16k tokens.
    qwen = shape_of(QWEN_2B)
    assert kv_bytes(qwen, 16384) == 192 * MIB
    assert sum(1 for b in qwen.kv_per_token if b) == 6  # one layer in four has attention
    assert round(qwen.state_bytes / MIB) == 18
    gemma = shape_of(GEMMA_E2B)
    full = sum(b * 16384 for b, w in zip(gemma.kv_per_token, gemma.window, strict=True) if not w)
    assert full == 96 * MIB
    assert all(b == 0 for b in gemma.kv_per_token[15:])  # shared with earlier layers


def test_a_file_without_a_language_model_is_refused() -> None:
    """A vision file is a GGUF file too, and a user can pick it by mistake."""
    with pytest.raises(GgufError, match="layers"):
        shape_of(GgufInfo("clip", {"clip.projector_type": "qwen3vl_merger"}, 1))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("block_count", 1 << 60),  # sizing it would need memory for every claimed layer
        ("block_count", -1),
        ("block_count", "24"),
        ("block_count", float("inf")),
        ("embedding_length", 1 << 62),
        ("attention.head_count_kv", -2),
        ("attention.head_count_kv", [2] * 23 + ["x"]),
        ("attention.key_length", [256]),
        ("full_attention_interval", -4),
        ("ssm.state_size", 1e300),
    ],
)
def test_a_model_file_with_impossible_numbers_is_refused(key: str, value: object) -> None:
    """A model file is untrusted input (ADR-0033): it must not decide how much SPA allocates."""
    broken = replace(QWEN_2B, metadata={**QWEN_2B.metadata, f"qwen35.{key}": value})
    with pytest.raises(GgufError):
        shape_of(broken)


def test_q8_cache_is_about_half() -> None:
    qwen = shape_of(QWEN_2B)
    assert kv_bytes(qwen, 16384, "q8_0") == int(192 * MIB * 34 / 64)


def test_a_roomy_gpu_takes_the_whole_model() -> None:
    p = place(shape_of(QWEN_2B), 16384, 8 * 1024 * MIB)
    assert p.gpu_layers == 25 and p.cache == "f16"  # every layer and the output head


def test_a_small_gpu_takes_some_layers_and_may_quantize_the_cache() -> None:
    qwen = shape_of(QWEN_2B)
    p = place(qwen, 65536, GPU_RESERVE + 900 * MIB)
    assert 0 < p.gpu_layers < 24
    assert p.ram_bytes > qwen.cpu_bytes  # the rest stays in system memory


def test_no_room_means_the_cpu() -> None:
    qwen = shape_of(QWEN_2B)
    assert place(qwen, 16384, 512 * MIB) == cpu_only(qwen, 16384)


def test_vision_takes_its_share_first() -> None:
    qwen = shape_of(QWEN_2B)
    free = 2900 * MIB
    assert place(qwen, 16384, free).gpu_layers == 25
    assert place(qwen, 16384, free, extra_gpu=900 * MIB).gpu_layers < 25


def test_the_system_memory_of_a_model_follows_its_gpu_layers() -> None:
    qwen = shape_of(QWEN_2B)
    whole, some = place(qwen, 16384, 8 * GIB), place(qwen, 65536, GPU_RESERVE + 900 * MIB)
    assert ram_bytes(qwen, 16384, "f16", whole.gpu_layers) == whole.ram_bytes == qwen.cpu_bytes
    assert ram_bytes(qwen, 65536, some.cache, some.gpu_layers) == some.ram_bytes
    assert ram_bytes(qwen, 16384, "f16", 0) == cpu_only(qwen, 16384).ram_bytes
    assert ram_bytes(qwen, 16384, "f16", 99) == qwen.cpu_bytes  # SPA's "every layer"


# ---- old prompts kept in memory (ADR-0074) ---------------------------------------------------
def test_a_saved_prompt_is_its_cache_its_state_and_its_checkpoints() -> None:
    qwen = shape_of(QWEN_2B)
    assert (
        saved_prompt_bytes(qwen, 16384, "f16") == 192 * MIB + (1 + CHECKPOINTS) * qwen.state_bytes
    )
    assert saved_prompt_bytes(qwen, 16384, "q8_0") < saved_prompt_bytes(qwen, 16384, "f16")
    # A sliding-window layer cannot go back either: its window is in every checkpoint.
    gemma = shape_of(GEMMA_E2B)
    window = sum(b * w for b, w in zip(gemma.kv_per_token, gemma.window, strict=True))
    assert window > 0
    full = kv_bytes(gemma, 16384)
    assert saved_prompt_bytes(gemma, 16384, "f16") == full + CHECKPOINTS * window


def test_the_prompt_cache_holds_the_chat_and_one_more_prompt() -> None:
    qwen = shape_of(QWEN_2B)
    roomy = prompt_cache_bytes(qwen, 16384, "f16", ram=64 * GIB, model_ram=0)
    assert roomy == 2 * saved_prompt_bytes(qwen, 16384, "f16")


def test_the_prompt_cache_never_outgrows_the_computer() -> None:
    qwen = shape_of(QWEN_2B)
    big = 262144  # a chat memory far past what these computers should give to old prompts
    for ram in (4, 8, 16, 32, 64):
        room = prompt_cache_bytes(qwen, big, "f16", ram=ram * GIB, model_ram=0)
        assert 0 < room <= ram * GIB // 8
    # A model that already takes nearly half the memory leaves less for old prompts, never none.
    tight = prompt_cache_bytes(qwen, big, "f16", ram=16 * GIB, model_ram=int(7.7 * GIB))
    assert 0 < tight < 16 * GIB // 8
    full = prompt_cache_bytes(qwen, big, "f16", ram=16 * GIB, model_ram=12 * GIB)
    assert 0 < full <= tight


@pytest.mark.parametrize(("ram", "context"), [(8, 16384), (16, 16384), (16, 32768)])
def test_a_full_chat_and_a_short_check_fit_beside_a_model_on_the_gpu(
    ram: int, context: int
) -> None:
    """2026-12-22: with 512 MB on an 8 GB computer, every check pushed the 4B model's long chat
    out, and it was read again: 107,180 tokens instead of 23,580. 1 GB was enough."""
    qwen = shape_of(QWEN_4B)
    on_gpu = ram_bytes(qwen, context, "f16", 99)
    room = prompt_cache_bytes(qwen, context, "f16", ram=ram * GIB, model_ram=on_gpu)
    assert room > saved_prompt_bytes(qwen, context, "f16") + 100 * MIB
    assert room + on_gpu < ram * GIB // 4


def test_an_ordinary_computer_gives_old_prompts_a_sixteenth() -> None:
    qwen = shape_of(QWEN_4B)
    on_gpu = ram_bytes(qwen, 8192, "f16", 99)
    assert prompt_cache_bytes(qwen, 8192, "f16", ram=16 * GIB, model_ram=on_gpu) == GIB


def test_an_unknown_model_or_computer_still_gets_a_limit() -> None:
    """0 would turn the cache off and -1 would remove the limit: neither may come out."""
    qwen = shape_of(QWEN_2B)
    assert prompt_cache_bytes(None, 16384, "f16", ram=0, model_ram=0) == CACHE_UNKNOWN
    assert prompt_cache_bytes(None, 16384, "f16", ram=8 * GIB, model_ram=0) == CACHE_UNKNOWN
    unknown_ram = prompt_cache_bytes(qwen, 262144, "f16", ram=0, model_ram=0)
    assert unknown_ram == CACHE_UNKNOWN
