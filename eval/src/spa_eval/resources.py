"""Resource measurement during a run (ADR-0015): peak memory of the model server and the GPU.

No third-party dependencies: the server process is found from the port it listens on with the
operating system's own tools (``netstat`` on Windows, ``ss``/``lsof`` elsewhere), its memory is
read with ``tasklist`` or ``/proc``/``ps``, and GPU memory with ``nvidia-smi`` when installed.
Everything is best-effort: anything that cannot be measured is reported as ``None``.

Notes:
- RAM is the server process's working set (Windows) or resident set (elsewhere), sampled; the
  true peak may fall between samples.
- GPU memory is the whole card's usage, so the baseline before the run is reported as well.
- Energy is not measured yet.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_TIMEOUT = 5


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
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        match = re.search(r"VmRSS:\s+(\d+) kB", status.read_text())
        return round(int(match.group(1)) / 1024, 1) if match else None
    out = _run(["ps", "-o", "rss=", "-p", str(pid)])
    return round(int(out.strip()) / 1024, 1) if out and out.strip().isdigit() else None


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
