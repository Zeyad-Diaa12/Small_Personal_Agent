"""Built-in tools that look at this computer: hardware and the running programs (read-only)."""

from __future__ import annotations

import csv
import ctypes
import io
import platform
import shutil
import string
import subprocess
import sys
from pathlib import Path
from typing import Any

from spa_core.runtime.hardware import detect
from spa_core.tools.base import Tool, object_schema, text_param, tool

MAX_PROCESSES = 40


def _disks() -> list[str]:
    if sys.platform == "win32":
        roots = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
    else:
        roots = ["/"]
    out = []
    for r in roots:
        try:
            u = shutil.disk_usage(r)
        except OSError:
            continue
        out.append(f"{r} {u.free / 1024**3:.0f} GB free of {u.total / 1024**3:.0f} GB")
    return out


def _battery() -> str | None:
    if sys.platform != "win32":
        return None

    class Status(ctypes.Structure):
        _fields_ = [
            ("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte),
            ("saver", ctypes.c_byte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong),
        ]  # fmt: skip

    s = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.flag == -128:  # type: ignore[attr-defined]
        return None
    percent = s.percent & 0xFF
    if percent == 255:
        return None  # no battery
    return f"{percent}%{' (charging)' if s.ac == 1 else ''}"


def _system_info(a: dict[str, Any]) -> str:
    hw = detect()
    lines = [
        f"System: {platform.system()} {platform.release()} ({platform.version()})",
        f"Processor: {platform.processor() or platform.machine()}, {hw.cpu_threads} threads",
        f"Memory: {hw.ram_gb} GB",
        f"Graphics: {hw.gpu_name or 'no dedicated GPU found'}"
        + (f", {hw.vram_gb} GB" if hw.vram_gb else ""),
        "Disks: " + "; ".join(_disks()),
    ]
    if battery := _battery():
        lines.append(f"Battery: {battery}")
    return "\n".join(lines)


def _list_processes(a: dict[str, Any]) -> str:
    want = str(a.get("name") or "").lower()
    rows: list[tuple[str, int, int]] = []  # name, pid, memory in KB
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=15,  # noqa: S607
            creationflags=0x0800_0000,
        ).stdout  # fmt: skip
        for r in csv.reader(io.StringIO(out)):
            if len(r) >= 5:
                kb = int("".join(c for c in r[4] if c.isdigit()) or 0)
                rows.append((r[0], int(r[1]), kb))
    else:
        out = subprocess.run(
            ["ps", "-eo", "pid=,rss=,comm="], capture_output=True, text=True, timeout=15,  # noqa: S607
        ).stdout  # fmt: skip
        for line in out.splitlines():
            parts = line.split(None, 2)
            if len(parts) == 3:
                rows.append((parts[2], int(parts[0]), int(parts[1])))
    if want:
        rows = [r for r in rows if want in r[0].lower()]
    rows.sort(key=lambda r: r[2], reverse=True)
    shown = [f"{n} (pid {pid}) {kb / 1024:.0f} MB" for n, pid, kb in rows[:MAX_PROCESSES]]
    more = f"\n... and {len(rows) - MAX_PROCESSES} more" if len(rows) > MAX_PROCESSES else ""
    return ("\n".join(shown) + more) if shown else "No matching programs are running."


def system_tools() -> list[Tool]:
    return [
        tool(
            "system_info",
            "This computer's system, processor, memory, graphics, free disk space and battery.",
            object_schema([]),
            risk="read_only",
            run=_system_info,
            companion_state="thinking",
        ),
        tool(
            "list_processes",
            "The running programs, largest memory first; optionally only those matching a name.",
            object_schema([], name=text_param("Part of a program name, e.g. 'chrome'.")),
            risk="read_only",
            run=_list_processes,
            companion_state="thinking",
        ),
    ]
