"""What this computer has: RAM, GPU and VRAM (local probes only, nothing leaves the device)."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass

GB = 1024**3


@dataclass(frozen=True)
class Hardware:
    ram_gb: float
    cpu_threads: int
    gpu_name: str | None
    vram_gb: float  # dedicated GPU memory, or unified memory on Apple Silicon
    unified: bool
    cpu_cores: int = 0  # physical cores; 0 when unknown (ADR-0033)

    @property
    def threads_for_model(self) -> int:
        """llama.cpp runs fastest with about one thread per physical core."""
        return max(2, self.cpu_cores or self.cpu_threads // 2)

    @property
    def tier(self) -> str:
        if self.vram_gb >= 12 or self.ram_gb >= 31:
            return "T3"
        if self.vram_gb >= 4 or self.ram_gb >= 15:
            return "T2"
        return "T1"


def total_ram() -> int:
    """This computer's memory in bytes; 0 when it cannot be read."""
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


def _physical_cores() -> int:
    """Physical CPU cores on Windows (GetLogicalProcessorInformation), 0 elsewhere."""
    if sys.platform != "win32":
        return 0
    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    size = ctypes.c_ulong(0)
    kernel.GetLogicalProcessorInformation(None, ctypes.byref(size))
    if not 0 < size.value < 1 << 20:
        return 0
    buffer = ctypes.create_string_buffer(size.value)
    if not kernel.GetLogicalProcessorInformation(buffer, ctypes.byref(size)):
        return 0
    pointer = ctypes.sizeof(ctypes.c_void_p)
    entry = pointer + 4 + 4 + 16  # mask, relationship (+padding), 16-byte union
    raw = buffer.raw[: size.value]
    # Relationship 0 is RelationProcessorCore: one entry per physical core.
    return sum(
        1
        for at in range(0, len(raw) - entry + 1, entry)
        if int.from_bytes(raw[at + pointer : at + pointer + 4], "little") == 0
    )


def detect() -> Hardware:
    ram = total_ram() / GB
    threads = os.cpu_count() or 4
    if sys.platform == "darwin" and platform.machine() == "arm64":
        # Apple Silicon shares memory with the GPU; about two thirds is usable for a model.
        return Hardware(round(ram, 1), threads, "Apple Silicon", round(ram * 0.66, 1), True)
    gpu = _nvidia()
    name, vram = gpu if gpu else (None, 0.0)
    return Hardware(round(ram, 1), threads, name, round(vram, 1), False, _physical_cores())
