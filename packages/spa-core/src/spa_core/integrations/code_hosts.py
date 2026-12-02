"""Programs that run what they are given: typing into them is running code (ADR-0027, ADR-0029).

Auto mode never skips approval for running code. With computer use, code can also be run by
typing: into a shell or an interpreter, the Run dialog, Start search or File Explorer's address
bar, or by double-clicking a script in File Explorer. So keyboard input and double-clicks
aimed at these programs count as running code, and starting one of them with launch_app does
too. Other apps can reach code through their own menus; this list covers the direct routes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from spa_core.integrations import private_windows

# Shells, terminals, interpreters and Windows' script hosts (by executable stem).
INTERPRETERS = frozenset(
    {
        "cmd", "powershell", "powershell_ise", "pwsh", "wt", "windowsterminal", "conhost",
        "openconsole", "bash", "sh", "zsh", "wsl", "wslhost", "mintty", "git-bash", "ssh",
        "python", "pythonw", "py", "pyw", "node", "deno", "bun", "ruby", "perl", "php", "java",
        "javaw", "lua", "r", "rscript", "mshta", "wscript", "cscript", "rundll32", "regsvr32",
        "msiexec", "certutil", "bitsadmin", "schtasks", "at", "reg", "regedit", "wmic",
        "msbuild", "installutil", "regasm", "regsvcs", "cmstp", "forfiles", "pcalua", "ftp",
        "control", "mmc", "sc", "netsh", "bcdedit", "diskpart", "runas", "msdt",
    }
)  # fmt: skip
# Programs that start whatever is typed or double-clicked in them.
LAUNCHERS = frozenset(
    {"explorer", "searchhost", "searchapp", "startmenuexperiencehost", "taskmgr", "shellhost"}
)
# Words in an app or window name the model gives that point at a shell.
HINTS = ("terminal", "console", "powershell", "command prompt", "bash", "shell")
# Words that name an interpreter wherever they appear in a name ("Python 3.13 (64-bit)",
# "Git CMD", "Node.js command prompt"). Short or common words stay out, so "Control Center"
# or "R Studio" are not caught by a word alone.
WORDS = frozenset(
    {
        "cmd", "powershell", "pwsh", "bash", "wsl", "python", "pythonw", "node", "node.js",
        "nodejs", "ruby", "perl", "php", "java", "lua", "mshta", "wscript", "cscript", "ssh",
        "irb", "ipython", "jupyter", "conda", "anaconda",
    }
)  # fmt: skip
# Actions whose input a code host would run.
INPUT_TOOLS = frozenset({"type_text", "set_value", "press_key", "hotkey", "double_click"})
# The Windows key with one of these opens Run (R), the power-user menu (X) or search (S, Q).
LAUNCH_KEYS = frozenset({"r", "x", "s", "q"})
WIN_KEYS = frozenset({"win", "windows", "super", "meta", "cmd", "lwin", "rwin"})


def _base(name: str) -> str:
    return name.strip().lower().replace("/", "\\").rsplit("\\", 1)[-1]


def _stem(name: str) -> str:
    return _base(name).removesuffix(".exe")


def is_interpreter(name: str) -> bool:
    """A shell, terminal, interpreter or script host, by executable or app name."""
    base = _base(name)
    words = {w.removesuffix(".exe") for w in re.split(r"[\s_()\[\],-]+", base) if w}
    return _stem(name) in INTERPRETERS or bool(words & WORDS) or any(h in base for h in HINTS)


def is_code_host(name: str) -> bool:
    """A program that runs what is typed into it: an interpreter or a launcher."""
    return is_interpreter(name) or _stem(name) in LAUNCHERS


def is_run_dialog(exe: str, title: str) -> bool:
    return _stem(exe) == "explorer" and title.strip().lower() == "run"


def launcher_chord(keys: Any) -> bool:
    """Whether keys (``["win", "r"]``, ``"win+r"`` or ``"win"``) open Run, search or Start."""
    if isinstance(keys, str):
        parts = keys.replace("-", "+").split("+")
    elif isinstance(keys, Iterable):
        parts = [str(k) for k in keys]
    else:
        return False
    tokens = {p.strip().lower() for p in parts if p.strip()}
    return bool(tokens & WIN_KEYS) and (tokens <= WIN_KEYS or bool(tokens & LAUNCH_KEYS))


def window_runs_code(pid: int | None, window_id: int | None) -> bool:
    """Whether the process or window (asked of Windows itself) runs what it is given."""
    if pid:
        exe = private_windows.process_exe(pid)
        if exe and is_code_host(exe):
            return True
    if window_id:
        owner, title = private_windows.window_owner_and_title(window_id)
        exe = private_windows.process_exe(owner) if owner else None
        if exe and (is_code_host(exe) or is_run_dialog(exe, title)):
            return True
    return False


def names_code_host(*names: Any) -> bool:
    """Whether an app or window name the model gave points at a code host or the Run dialog."""
    return any(
        isinstance(n, str) and (is_code_host(n) or n.strip().lower() == "run") for n in names
    )
