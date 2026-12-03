"""The GPUs a llama.cpp build can use, as it reports them itself (ADR-0033).

``llama-server --list-devices`` names each device with its total and free memory, for any
vendor the build supports, so SPA needs no vendor tools to find a GPU.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

MIB = 1 << 20
_LINE = re.compile(r"^\s*(\w+\d+):\s*(.+?)\s*\((\d+) MiB,\s*(\d+) MiB free\)\s*$")
# GPUs built into the processor share system memory: they report much of the RAM as theirs,
# yet are usually slower than the CPU's own cores for a model. A dedicated GPU is preferred.
_INTEGRATED = re.compile(
    r"UHD|Iris|Intel\(R\) Graphics|Radeon\(TM\) Graphics|Radeon Graphics|Vega \d+ Graphics"
    r"|Adreno|Microsoft Basic",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Device:
    id: str  # what --device takes, e.g. "Vulkan1"
    name: str
    total: int  # bytes
    free: int  # bytes
    integrated: bool


def parse(text: str) -> list[Device]:
    out = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            name = m.group(2)
            out.append(
                Device(m.group(1), name, int(m.group(3)) * MIB, int(m.group(4)) * MIB,
                       bool(_INTEGRATED.search(name)))
            )  # fmt: skip
    return out


def list_devices(binary: Path) -> list[Device]:
    """The devices this llama-server can use; empty if it cannot say."""
    try:
        done = subprocess.run(  # noqa: S603 - the configured or bundled llama-server
            [str(binary), "--list-devices"], capture_output=True, text=True, timeout=30,
            cwd=binary.parent, creationflags=0x0800_0000 if sys.platform == "win32" else 0,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return []
    return parse(done.stdout + "\n" + done.stderr)


_seen: dict[Path, tuple[float, list[Device]]] = {}


def cached_devices(binary: Path, max_age: float = 60.0) -> list[Device]:
    """``list_devices``, asked at most once a minute: the Model page asks on every visit."""
    now = time.monotonic()
    hit = _seen.get(binary)
    if hit is None or now - hit[0] > max_age:
        hit = _seen[binary] = (now, list_devices(binary))
    return hit[1]


def best_gpu(devices: list[Device]) -> Device | None:
    """The dedicated GPU with the most free memory; an integrated one only if it is alone."""
    dedicated = [d for d in devices if not d.integrated]
    pool = dedicated or devices
    return max(pool, key=lambda d: d.free, default=None)
