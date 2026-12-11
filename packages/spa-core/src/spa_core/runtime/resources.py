"""On-demand resident memory and dedicated GPU memory telemetry."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Protocol, TypedDict
from uuid import UUID

_MIB = 1024**2
_GPU_TTL_S = 3.0
_gpu_lock = threading.Lock()
_gpu_cache: tuple[float, int | None, int | None] | None = None


class ResourceSnapshot(TypedDict):
    core_mb: float | None
    llama_mb: float | None
    total_mb: float | None
    vram_used_mb: float | None
    vram_total_mb: float | None
    model_state: str


class _Model(Protocol):
    @property
    def pid(self) -> int | None: ...

    @property
    def status(self) -> Mapping[str, object]: ...


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("page_fault_count", ctypes.c_uint32),
        ("peak_working_set", ctypes.c_size_t),
        ("working_set", ctypes.c_size_t),
        ("quota_peak_paged_pool", ctypes.c_size_t),
        ("quota_paged_pool", ctypes.c_size_t),
        ("quota_peak_nonpaged_pool", ctypes.c_size_t),
        ("quota_nonpaged_pool", ctypes.c_size_t),
        ("pagefile_usage", ctypes.c_size_t),
        ("peak_pagefile_usage", ctypes.c_size_t),
    ]


def _windows_rss(pid: int) -> int | None:
    if sys.platform != "win32":
        return None
    kernel = ctypes.windll.kernel32
    handle_type = ctypes.c_void_p
    open_process = kernel.OpenProcess
    open_process.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    open_process.restype = handle_type
    memory_info = kernel.K32GetProcessMemoryInfo
    memory_info.argtypes = (handle_type, ctypes.POINTER(_ProcessMemoryCounters), ctypes.c_uint32)
    close = kernel.CloseHandle
    close.argtypes = (handle_type,)
    process = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        info = _ProcessMemoryCounters()
        info.cb = ctypes.sizeof(info)
        return int(info.working_set) if memory_info(process, ctypes.byref(info), info.cb) else None
    finally:
        close(process)


def _rss(pid: int) -> int | None:
    try:
        if sys.platform == "win32":
            return _windows_rss(pid)
        with Path(f"/proc/{pid}/status").open(encoding="utf-8") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (AttributeError, ctypes.ArgumentError, OSError, ValueError, IndexError):
        pass
    return None


class _CounterValue(ctypes.Structure):
    _fields_ = [("status", ctypes.c_uint32), ("value", ctypes.c_int64)]


class _CounterItem(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("counter", _CounterValue)]


def _windows_vram_used() -> int | None:
    if sys.platform != "win32":
        return None
    pdh = ctypes.windll.pdh
    query = ctypes.c_void_p()
    if pdh.PdhOpenQueryW(None, ctypes.c_size_t(0), ctypes.byref(query)) != 0:
        return None
    try:
        counter = ctypes.c_void_p()
        if pdh.PdhAddEnglishCounterW(
            query, r"\GPU Adapter Memory(*)\Dedicated Usage", ctypes.c_size_t(0),
            ctypes.byref(counter),
        ) != 0:  # fmt: skip
            return None
        if pdh.PdhCollectQueryData(query) != 0:
            return None
        size, count = ctypes.c_uint32(), ctypes.c_uint32()
        get_values = pdh.PdhGetFormattedCounterArrayW
        args = (counter, 0x400, ctypes.byref(size), ctypes.byref(count))  # PDH_FMT_LARGE
        result = get_values(*args, None) & 0xFFFF_FFFF
        if result != 0x800007D2 or not 0 < size.value <= _MIB:  # PDH_MORE_DATA
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if get_values(*args, buffer) or count.value * ctypes.sizeof(_CounterItem) > len(buffer):
            return None
        values = ctypes.cast(buffer, ctypes.POINTER(_CounterItem))
        active = [
            values[i].counter.value
            for i in range(count.value)
            if values[i].counter.status in (0, 1)
        ]
        return sum(active) if active else None
    finally:
        pdh.PdhCloseQuery(query)


class _Adapter(ctypes.Structure):
    _fields_ = [
        ("description", ctypes.c_wchar * 128),
        ("vendor_id", ctypes.c_uint32), ("device_id", ctypes.c_uint32),
        ("subsys_id", ctypes.c_uint32), ("revision", ctypes.c_uint32),
        ("dedicated_memory", ctypes.c_size_t), ("dedicated_system_memory", ctypes.c_size_t),
        ("shared_system_memory", ctypes.c_size_t), ("luid", ctypes.c_uint32 * 2),
        ("flags", ctypes.c_uint32),
    ]  # fmt: skip


def _windows_vram_total() -> int | None:
    if sys.platform != "win32":
        return None
    factory = ctypes.c_void_p()
    iid = (ctypes.c_ubyte * 16).from_buffer_copy(
        UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le  # IDXGIFactory1
    )
    if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0:
        return None
    com = ctypes.c_void_p
    release = ctypes.WINFUNCTYPE(ctypes.c_uint32, com)
    enum_adapter = ctypes.WINFUNCTYPE(ctypes.c_long, com, ctypes.c_uint32, ctypes.POINTER(com))
    get_desc = ctypes.WINFUNCTYPE(ctypes.c_long, com, ctypes.POINTER(_Adapter))

    def vtable(obj: ctypes.c_void_p) -> ctypes.Array[ctypes.c_void_p]:
        return ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(com * 16))).contents.contents

    factory_table = vtable(factory)
    capacities: list[int] = []
    try:
        for index in range(64):
            adapter = ctypes.c_void_p()
            if enum_adapter(factory_table[12])(factory, index, ctypes.byref(adapter)) != 0:
                break
            table = vtable(adapter)
            try:
                desc = _Adapter()
                if get_desc(table[10])(adapter, ctypes.byref(desc)) == 0 and not desc.flags & 2:
                    capacities.append(int(desc.dedicated_memory))  # skip software adapters
            finally:
                release(table[2])(adapter)
    finally:
        release(factory_table[2])(factory)
    return sum(capacities) if capacities else None


def _probe_vram() -> tuple[int | None, int | None]:
    if sys.platform == "win32":
        used = total = None
        with suppress(AttributeError, ctypes.ArgumentError, OSError, ValueError):
            used = _windows_vram_used()
        with suppress(AttributeError, ctypes.ArgumentError, OSError, ValueError):
            total = _windows_vram_total()
        return used, total
    pairs = []
    try:
        for path in Path("/sys/class/drm").glob("card[0-9]*/device/mem_info_vram_total"):
            used = path.with_name("mem_info_vram_used")
            pairs.append((int(used.read_text()), int(path.read_text())))
    except (OSError, ValueError):
        pass
    if not pairs:
        return None, None
    return sum(used for used, _ in pairs), sum(total for _, total in pairs)


def _cached_vram() -> tuple[int | None, int | None]:
    global _gpu_cache
    with _gpu_lock:
        if _gpu_cache is None or time.monotonic() - _gpu_cache[0] >= _GPU_TTL_S:
            used, total = _probe_vram()
            _gpu_cache = (time.monotonic(), used, total)
        return _gpu_cache[1:]


def resource_snapshot(llama: _Model) -> ResourceSnapshot:
    """Report resident memory for core and its managed child, plus machine-wide VRAM."""
    core = _rss(os.getpid())
    pid = llama.pid
    child = _rss(pid) if pid is not None else 0
    used, total = _cached_vram()

    def mb(raw: int | None) -> float | None:
        return round(raw / _MIB, 1) if raw is not None else None

    return {
        "core_mb": mb(core),
        "llama_mb": mb(child),
        "total_mb": mb(core + child) if core is not None and child is not None else None,
        "vram_used_mb": mb(used),
        "vram_total_mb": mb(total),
        "model_state": str(llama.status.get("state", "unknown")),
    }
