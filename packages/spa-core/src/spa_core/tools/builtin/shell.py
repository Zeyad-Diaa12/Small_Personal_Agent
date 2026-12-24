"""The ``run_command`` tool: one shell command, shown to the user before it runs.

It is destructive by definition (a command can do anything), so it asks every time with
"Allow once" only, even if the user lowers its risk (ADR-0012). It runs in an allowed folder,
never elevated, with a time limit, and its output is clipped.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.tools.base import (
    Tool,
    ToolFailed,
    absolute_path,
    arg_paths,
    object_schema,
    text_param,
    tool,
)

TIMEOUT_S = 60
MAX_OUTPUT_CHARS = 6_000
# Asking Windows for administrator rights is never done by the agent.
_ELEVATE = re.compile(r"-verb\s+runas|\brunas(\.exe)?\b|\bsudo\b|\bgsudo\b", re.IGNORECASE)


def _inside(path: Path, folders: list[str]) -> bool:
    p = path.resolve()
    return any(p.is_relative_to(Path(f).expanduser().resolve()) for f in folders)


def _clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    return f"{text[:half]}\n... [{len(text) - MAX_OUTPUT_CHARS} characters cut] ...\n{text[-half:]}"


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],  # noqa: S607
            capture_output=True, creationflags=0x0800_0000,
        )  # fmt: skip
    else:  # the command runs in a session of its own, so this reaches what it started
        os.killpg(proc.pid, signal.SIGKILL)
    proc.kill()


def _run_command(allowed: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        command = str(a["command"]).strip()
        if not command:
            raise ToolFailed("Error: the command is empty.", kind="INVALID_ARGS")
        if _ELEVATE.search(command):
            raise ToolFailed(
                "Error: SPA never runs commands as administrator.", kind="PERMISSION_OR_LOCKED"
            )
        folder = absolute_path(str(a["folder"]))
        if not folder.is_dir():
            raise ToolFailed(
                f"Error: the folder {folder} does not exist.", kind="NOT_FOUND", target=folder.name
            )
        if not _inside(folder, allowed()):
            raise ToolFailed(
                f"Error: commands only run inside your allowed folders; {folder} is not one. "
                "Add it in Settings > Allowed folders.",
                kind="PERMISSION_OR_LOCKED",
            )
        if sys.platform == "win32":
            args = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + command]  # fmt: skip
            flags = 0x0800_0000 | 0x0000_0200  # no window, own process group
        else:
            args, flags = ["/bin/sh", "-c", command], 0
        proc = subprocess.Popen(  # noqa: S603 - the user approved this exact command
            args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=flags, start_new_session=sys.platform != "win32",
        )  # fmt: skip
        try:
            out, _ = proc.communicate(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            out, _ = proc.communicate()
            raise ToolFailed(
                _clip(out or "") + f"\n[stopped after {TIMEOUT_S} seconds]",
                kind="EXTERNAL_RATE_OR_BLOCK",
            ) from None
        output = _clip(out.strip()) or "(no output)"
        if proc.returncode != 0:
            raise ToolFailed(f"The command failed with exit code {proc.returncode}.\n{output}")
        return f"The command finished.\n{output}"

    return run


def shell_tools(allowed: Callable[[], list[str]]) -> list[Tool]:
    return [
        tool(
            "run_command",
            "Run one PowerShell command in a folder (Windows; sh elsewhere). The user sees the "
            "exact command and approves it every time. Prefer the other tools when one fits.",
            object_schema(
                ["command", "folder"],
                command=text_param("The command line."),
                folder=text_param("Absolute path of an allowed folder to run it in."),
            ),
            risk="destructive",
            run=_run_command(allowed),
            always_ask=True,
            side_effects=("system",),
            companion_state="tool_use",
            writes=arg_paths("folder"),
            executes=lambda a: True,
            # A command can print anything: a downloaded page or one of the user's own files.
            untrusted=True,
            private=lambda a: True,
        ),
    ]
