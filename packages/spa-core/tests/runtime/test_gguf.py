"""The GGUF header reader (ADR-0033): right on good files, safe on bad ones."""

from __future__ import annotations

import contextlib
import random
import struct
from pathlib import Path
from typing import Any

import pytest
from spa_core.runtime.gguf import MAX_STRING, GgufError, read_gguf


def _str(s: str) -> bytes:
    b = s.encode()
    return struct.pack("<Q", len(b)) + b


def _value(v: Any) -> bytes:
    if isinstance(v, bool):
        return struct.pack("<I?", 7, v)
    if isinstance(v, int):
        return struct.pack("<IQ", 10, v)
    if isinstance(v, float):
        return struct.pack("<If", 6, v)
    if isinstance(v, str):
        return struct.pack("<I", 8) + _str(v)
    if isinstance(v, list) and v and isinstance(v[0], str):
        return struct.pack("<IIQ", 9, 8, len(v)) + b"".join(_str(x) for x in v)
    if isinstance(v, list):
        return struct.pack("<IIQ", 9, 5, len(v)) + b"".join(struct.pack("<i", x) for x in v)
    raise TypeError(v)


def gguf(path: Path, meta: dict[str, Any], tensors: list[tuple[str, int]]) -> Path:
    """A GGUF file whose tensors have the given byte sizes (contents are zeros)."""
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(meta))
    head += b"".join(_str(k) + _value(v) for k, v in meta.items())
    offset, table = 0, b""
    for name, size in tensors:
        table += _str(name) + struct.pack("<I", 1) + struct.pack("<Q", size) + struct.pack("<I", 0)
        table += struct.pack("<Q", offset)
        offset += size
    body = head + table
    body += b"\0" * (-len(body) % 32)
    path.write_bytes(body + b"\0" * offset)
    return path


META = {
    "general.architecture": "qwen35",
    "qwen35.block_count": 2,
    "qwen35.attention.head_count_kv": 2,
    "tokenizer.ggml.tokens": ["a", "b", "c"],
}


def test_reads_architecture_metadata_and_sizes(tmp_path: Path) -> None:
    tensors = [
        ("token_embd.weight", 1000), ("blk.0.attn_q.weight", 300), ("blk.0.ffn_up.weight", 200),
        ("blk.1.attn_q.weight", 500), ("output.weight", 64),
    ]  # fmt: skip
    info = read_gguf(gguf(tmp_path / "m.gguf", META, tensors))
    assert info.arch == "qwen35" and info.get("block_count") == 2
    assert info.get("attention.head_count_kv") == 2
    assert info.layer_bytes == {0: 500, 1: 500}
    assert info.other_bytes == 1064
    assert "tokenizer.ggml.tokens" not in info.metadata  # long lists are not kept


def test_rejects_files_that_are_not_gguf(tmp_path: Path) -> None:
    bad = tmp_path / "x.gguf"
    bad.write_bytes(b"NOPE" + b"\0" * 64)
    with pytest.raises(GgufError, match="not a GGUF"):
        read_gguf(bad)


def test_rejects_oversized_counts_and_strings(tmp_path: Path) -> None:
    huge = tmp_path / "huge.gguf"
    huge.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 10**12, 1))
    with pytest.raises(GgufError):
        read_gguf(huge)
    long = tmp_path / "long.gguf"
    long.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", MAX_STRING + 1))
    with pytest.raises(GgufError, match="oversized"):
        read_gguf(long)


def test_a_table_that_points_past_the_file_is_refused(tmp_path: Path) -> None:
    path = gguf(tmp_path / "m.gguf", META, [("blk.0.w", 100), ("blk.1.w", 100)])
    path.write_bytes(path.read_bytes()[:-150])  # the second tensor now starts past the end
    with pytest.raises(GgufError, match="does not match"):
        read_gguf(path)


def test_random_damage_never_crashes_or_hangs(tmp_path: Path) -> None:
    good = gguf(tmp_path / "m.gguf", META, [("blk.0.w", 64), ("blk.1.w", 64)]).read_bytes()
    rng = random.Random(7)  # noqa: S311 - reproducible test damage, not security
    target = tmp_path / "damaged.gguf"
    for _ in range(300):
        data = bytearray(good)
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        if rng.random() < 0.3:
            data = data[: rng.randrange(len(data))]
        target.write_bytes(bytes(data))
        with contextlib.suppress(GgufError):  # refusing is fine; anything else is a bug
            read_gguf(target)
