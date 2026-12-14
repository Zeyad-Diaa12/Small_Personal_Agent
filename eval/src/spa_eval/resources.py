"""Resource measurement during a run (ADR-0015): peak memory of the model server and the GPU.

No third-party dependencies: the server process is found from the port it listens on with the
operating system's own tools (``netstat`` on Windows, ``ss``/``lsof`` elsewhere), its memory is
read with ``tasklist`` or ``/proc``/``ps``, and GPU memory with ``nvidia-smi`` when installed.
Everything is best-effort: anything that cannot be measured is reported as ``None``.
The ADR-0058 idle budget is sampled separately across the supplied process trees.

Notes:
- RAM is the server process's working set (Windows) or resident set (elsewhere), sampled; the
  true peak may fall between samples.
- GPU memory is the whole card's usage, so the baseline before the run is reported as well.
- Energy is not measured yet.
"""

from __future__ import annotations

import ctypes
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from ctypes import wintypes
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_TIMEOUT = 5
_MIB = 1024**2
IDLE_BUDGET_MB = 200


def _run(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - fixed commands, no shell
            cmd, capture_output=True, text=True, timeout=_TIMEOUT, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout


def find_listening_pid(port: int) -> int | None:
    """The PID of the process listening on a local TCP port, if the OS tells us."""
    system = platform.system()
    if system == "Windows":
        out = _run(["netstat", "-ano", "-p", "TCP"])
        for line in (out or "").splitlines():
            # Proto, local, foreign, state (localized, so not used), PID. A listening socket
            # has a wildcard foreign address such as 0.0.0.0:0 or [::]:0.
            parts = line.split()
            if (
                len(parts) >= 5
                and parts[1].rsplit(":", 1)[-1] == str(port)
                and parts[2].endswith(":0")
                and parts[-1].isdigit()
            ):
                return int(parts[-1])
        return None
    if shutil.which("ss"):
        out = _run(["ss", "-ltnpH", f"sport = :{port}"])
        match = re.search(r"pid=(\d+)", out or "")
        if match:
            return int(match.group(1))
    if shutil.which("lsof"):
        out = _run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"])
        if out and out.split():
            return int(out.split()[0])
    return None


def process_memory_mb(pid: int) -> float | None:
    system = platform.system()
    if system == "Windows":
        out = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
        match = re.search(r'"([\d.,\s]+) K"', out or "")
        if match:
            return round(int(re.sub(r"\D", "", match.group(1))) / 1024, 1)
        return None
    rss = _rss_bytes(pid)
    return round(rss / _MIB, 1) if rss is not None else None


def _rss_bytes(pid: int) -> int | None:
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        out = (_run(["ps", "-o", "rss=", "-p", str(pid)]) or "").strip()
        return int(out) * 1024 if out.isdigit() else None
    match = re.search(r"VmRSS:\s+(\d+) kB", status)
    return int(match[1]) * 1024 if match else None


class _MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _MemoryCountersEx2(_MemoryCounters):
    _fields_ = [
        ("PrivateWorkingSetSize", ctypes.c_size_t),
        ("SharedCommitUsage", ctypes.c_uint64),
    ]


def _windows_memory(pid: int) -> tuple[int | None, int | None]:
    """Private and total resident bytes. Older Windows builds only report the latter."""
    if sys.platform != "win32":
        return None, None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel.OpenProcess
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_process.restype = wintypes.HANDLE
    get_memory = kernel.K32GetProcessMemoryInfo
    get_memory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    get_memory.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    query_limited_information = 0x1000
    handle = open_process(query_limited_information, False, pid)
    if not handle:
        return None, None
    try:
        extended = _MemoryCountersEx2()
        extended.cb = ctypes.sizeof(extended)
        if get_memory(handle, ctypes.byref(extended), extended.cb):
            return extended.PrivateWorkingSetSize, extended.WorkingSetSize
        counters = _MemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if get_memory(handle, ctypes.byref(counters), counters.cb):
            return None, counters.WorkingSetSize
        return None, None
    finally:
        close(handle)


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _windows_parents() -> dict[int, int] | None:
    if sys.platform != "win32":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot.restype = wintypes.HANDLE
    first, next_process = kernel.Process32FirstW, kernel.Process32NextW
    for fn in (first, next_process):
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
        fn.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    snap_process = 0x00000002
    handle = snapshot(snap_process, 0)
    if handle == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        if not first(handle, ctypes.byref(entry)):
            return None
        parents = {entry.th32ProcessID: entry.th32ParentProcessID}
        while next_process(handle, ctypes.byref(entry)):
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
        # ERROR_NO_MORE_FILES is the normal end of a Toolhelp snapshot.
        return parents if ctypes.get_last_error() == 18 else None
    finally:
        close(handle)


def _unix_parents() -> dict[int, int] | None:
    proc = Path("/proc")
    if not proc.is_dir():
        out = _run(["ps", "-axo", "pid=,ppid="])
        if out is None:
            return None
        return {int(pid): int(ppid) for pid, ppid in re.findall(r"(?m)^\s*(\d+)\s+(\d+)$", out)}
    parents = {}
    for path in proc.iterdir():
        if not path.name.isdecimal():
            continue
        try:
            status = (path / "status").read_text(encoding="utf-8")
        except (FileNotFoundError, ProcessLookupError):
            continue  # exited during enumeration
        match = re.search(r"(?m)^PPid:\s+(\d+)", status)
        if match:
            parents[int(path.name)] = int(match[1])
    return parents


@dataclass(frozen=True)
class IdleBudgetSample:
    """One tree sample, in MiB. A missing process leaves the budget verdict unknown."""

    root_pids: tuple[int, ...]
    memory_mb_by_pid: dict[int, float | None]
    metric: str
    tree_known: bool

    @property
    def total_mb(self) -> float | None:
        values = self.memory_mb_by_pid.values()
        if self.tree_known and values and None not in values:
            return sum(mb for mb in values if mb is not None)
        return None

    @property
    def within_budget(self) -> bool | None:
        total = self.total_mb
        return total < IDLE_BUDGET_MB if total is not None else None

    @classmethod
    def capture(cls, pids: Iterable[int]) -> IdleBudgetSample:
        """Sample roots and their descendants once. Pass separate roots for detached processes."""
        roots = tuple(sorted(set(pids)))
        if any(pid <= 0 for pid in roots):
            raise ValueError("process IDs must be positive")
        windows = platform.system() == "Windows"
        try:
            parents = _windows_parents() if windows else _unix_parents()
        except OSError:
            parents = None
        children: dict[int, list[int]] = {}
        for child, parent in (parents or {}).items():
            children.setdefault(parent, []).append(child)
        tree = set(roots)
        pending = list(roots)
        while pending:
            for child in children.get(pending.pop(), ()):
                if child not in tree:
                    tree.add(child)
                    pending.append(child)
        readings = {}
        for pid in sorted(tree):
            try:
                readings[pid] = _windows_memory(pid) if windows else (None, _rss_bytes(pid))
            except OSError:
                readings[pid] = (None, None)
        # Use the same metric for every process, even if only one needed the RSS fallback.
        private = windows and bool(readings) and all(p is not None for p, _ in readings.values())
        index = 0 if private else 1
        memory = {
            pid: value / _MIB if value is not None else None
            for pid, value in ((pid, ws[index]) for pid, ws in readings.items())
        }
        tree_known = parents is not None and set(roots) <= parents.keys()
        return cls(roots, memory, "private_working_set" if private else "rss", tree_known)


def measure_process_tree_mb(pids: Iterable[int]) -> float | None:
    """Total resident memory of the given process trees, or None if incomplete."""
    return IdleBudgetSample.capture(pids).total_mb


def gpu_memory_mb() -> float | None:
    """Memory used on the first NVIDIA GPU (whole card), or None."""
    if not shutil.which("nvidia-smi"):
        return None
    out = _run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"])
    try:
        return float(out.splitlines()[0]) if out else None
    except (ValueError, IndexError):
        return None


@dataclass
class ResourceReport:
    server_pid: int | None
    peak_server_ram_mb: float | None
    gpu_memory_before_mb: float | None
    peak_gpu_memory_mb: float | None
    samples: int
    interval_s: float
    note: str = "sampled peaks; GPU figures are whole-card usage; energy not measured"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ResourceSampler:
    """Samples in a background thread while a run is in progress (use as a context manager)."""

    def __init__(self, port: int | None, interval_s: float = 1.0) -> None:
        self.interval_s = interval_s
        self.pid = find_listening_pid(port) if port else None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._ram: list[float] = []
        self._gpu: list[float] = []
        self._gpu_before: float | None = None

    def _sample(self) -> None:
        if self.pid is not None:
            ram = process_memory_mb(self.pid)
            if ram is not None:
                self._ram.append(ram)
        gpu = gpu_memory_mb()
        if gpu is not None:
            self._gpu.append(gpu)

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._sample()

    def __enter__(self) -> ResourceSampler:
        self._gpu_before = gpu_memory_mb()
        self._sample()
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=self.interval_s + _TIMEOUT)
        self._sample()

    def report(self) -> ResourceReport:
        return ResourceReport(
            server_pid=self.pid,
            peak_server_ram_mb=max(self._ram) if self._ram else None,
            gpu_memory_before_mb=self._gpu_before,
            peak_gpu_memory_mb=max(self._gpu) if self._gpu else None,
            samples=max(len(self._ram), len(self._gpu)),
            interval_s=self.interval_s,
        )


def speed_summary(timings: list[dict[str, Any]]) -> dict[str, float | None]:
    """Mean engine speed over requests (``spa_model.Timings`` as dicts; gaps are skipped)."""

    def mean(attr: str) -> float | None:
        values = [t[attr] for t in timings if t and t.get(attr)]
        return round(sum(values) / len(values), 3) if values else None

    return {
        "prompt_s_mean": mean("prompt_s"),
        "prompt_tokens_per_s_mean": mean("prompt_tokens_per_s"),
        "generation_tokens_per_s_mean": mean("generation_tokens_per_s"),
    }


def measure(fn: Any, port: int | None, interval_s: float = 1.0) -> tuple[Any, dict[str, Any]]:
    """Run ``fn()`` while sampling; returns (result, resource dict)."""
    start = time.perf_counter()
    with ResourceSampler(port, interval_s) as sampler:
        result = fn()
    data = sampler.report().to_dict()
    data["wall_s"] = round(time.perf_counter() - start, 3)
    return result, data
