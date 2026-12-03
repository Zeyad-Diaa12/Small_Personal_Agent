"""Model sizing from the GGUF header (ADR-0033), on shapes like the real models."""

from __future__ import annotations

from spa_core.runtime.gguf import GgufInfo
from spa_core.runtime.sizing import GPU_RESERVE, MIB, cpu_only, kv_bytes, place, shape_of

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
