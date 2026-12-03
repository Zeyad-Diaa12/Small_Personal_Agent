"""Reading a GGUF model file's header: what the model is made of (ADR-0033).

Only the header is read: the metadata and the tensor table, never the weights. A model file
is untrusted input, so every count and length is bounded and a malformed file raises
``GgufError`` instead of reading far or allocating much.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

MAGIC = b"GGUF"
MAX_KEYS = 100_000
MAX_TENSORS = 100_000
MAX_ARRAY = 2_000_000  # a tokenizer's vocabulary is the largest array (~260k entries)
MAX_STRING = 1 << 20
MAX_HEADER = 256 << 20  # bytes read before giving up
MAX_DIMS = 8

_SCALARS = {
    0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q",
    12: "<d",
}  # fmt: skip
_STRING, _ARRAY = 8, 9
_LAYER = re.compile(r"^blk\.(\d+)\.")


class GgufError(ValueError):
    """The file is not a GGUF model SPA can read."""


@dataclass(frozen=True)
class GgufInfo:
    arch: str
    metadata: dict[str, Any]  # small values only; big arrays are summarized by length
    file_size: int
    layer_bytes: dict[int, int] = field(default_factory=dict)  # weights per block
    other_bytes: int = 0  # embeddings, output head and the rest
    tensor_bytes: dict[str, int] = field(default_factory=dict)  # those other tensors by name

    def get(self, key: str, default: Any = None) -> Any:
        """A model-specific value, e.g. ``get("block_count")`` for ``<arch>.block_count``."""
        return self.metadata.get(f"{self.arch}.{key}", default)

    @property
    def block_count(self) -> int:
        return int(self.get("block_count", len(self.layer_bytes)) or 0)


class _Reader:
    def __init__(self, stream: BinaryIO) -> None:
        self._s = stream
        self.read_bytes = 0

    def take(self, n: int) -> bytes:
        self.read_bytes += n
        if self.read_bytes > MAX_HEADER:
            raise GgufError("The model file's header is too large.")
        data = self._s.read(n)
        if len(data) != n:
            raise GgufError("The model file ends early.")
        return data

    def unpack(self, fmt: str) -> Any:
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self) -> str:
        n = self.unpack("<Q")
        if n > MAX_STRING:
            raise GgufError("The model file has an oversized text value.")
        return self.take(n).decode("utf-8", errors="replace")

    def value(self, kind: int) -> Any:
        if kind in _SCALARS:
            return self.unpack(_SCALARS[kind])
        if kind == _STRING:
            return self.string()
        if kind == _ARRAY:
            item, count = self.unpack("<I"), self.unpack("<Q")
            if count > MAX_ARRAY or item == _ARRAY:
                raise GgufError("The model file has an unsupported list.")
            if item == _STRING:  # e.g. the vocabulary: skip, keep its length only
                for _ in range(count):
                    self.string()
                return _Skipped(count)
            if item not in _SCALARS:
                raise GgufError("The model file has an unknown value type.")
            fmt = _SCALARS[item]
            raw = self.take(struct.calcsize(fmt) * count)
            values = list(struct.unpack(f"<{count}{fmt[1]}", raw))
            return values if count <= 4096 else _Skipped(count)
        raise GgufError("The model file has an unknown value type.")


@dataclass(frozen=True)
class _Skipped:
    """A long list that SPA does not need, kept only as its length."""

    length: int


def read_gguf(path: Path) -> GgufInfo:
    """The model's architecture, metadata and weight sizes per layer."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        r = _Reader(stream)
        if r.take(4) != MAGIC:
            raise GgufError("This is not a GGUF model file.")
        version = r.unpack("<I")
        if version not in (2, 3):
            raise GgufError(f"GGUF version {version} is not supported.")
        tensors, keys = r.unpack("<Q"), r.unpack("<Q")
        if tensors > MAX_TENSORS or keys > MAX_KEYS:
            raise GgufError("The model file's header is too large.")
        metadata: dict[str, Any] = {}
        for _ in range(keys):
            key = r.string()
            metadata[key] = r.value(r.unpack("<I"))
        table: list[tuple[str, int]] = []
        for _ in range(tensors):
            name = r.string()
            dims = r.unpack("<I")
            if dims > MAX_DIMS:
                raise GgufError("The model file has a malformed tensor.")
            r.take(8 * dims + 4)  # shape and type: sizes come from the offsets instead
            table.append((name, r.unpack("<Q")))
        header_end = r.read_bytes

    align = metadata.get("general.alignment", 32)
    if not isinstance(align, int) or align <= 0 or align & (align - 1):
        raise GgufError("The model file has a bad alignment.")
    data_start = (header_end + align - 1) // align * align
    order = sorted(table, key=lambda t: t[1])
    layer_bytes: dict[int, int] = {}
    others: dict[str, int] = {}
    for i, (name, offset) in enumerate(order):
        end = order[i + 1][1] if i + 1 < len(order) else size - data_start
        if end < offset or data_start + end > size:
            raise GgufError("The model file's tensor table does not match its size.")
        match = _LAYER.match(name)
        if match:
            layer = int(match.group(1))
            layer_bytes[layer] = layer_bytes.get(layer, 0) + end - offset
        else:
            others[name] = others.get(name, 0) + end - offset

    arch = metadata.get("general.architecture")
    if not isinstance(arch, str) or not arch:
        raise GgufError("The model file does not name its architecture.")
    small = {k: v for k, v in metadata.items() if not isinstance(v, _Skipped)}
    return GgufInfo(arch, small, size, layer_bytes, sum(others.values()), others)
