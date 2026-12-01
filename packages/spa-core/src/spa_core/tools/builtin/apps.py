"""Built-in tools that open things for the user: files and folders, web pages, apps.

Opening is not reading: these hand the item to the program the user would use, and the result
is only a confirmation. What may run without asking:
- Folders, and documents and media of well-known types, open like a double-click. Outside
  the allowed folders this asks first.
- Anything else asks first.
- Executables, scripts, shortcuts and macro-enabled documents can run code, so they count as
  destructive: asked every time, "Allow once" only (ADR-0012).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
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

# Opened like a double-click, without asking inside the allowed folders.
SAFE_TYPES = frozenset(
    [
        ".txt",
        ".md",
        ".csv",
        ".log",
        ".json",
        ".xml",
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        ".odt",
        ".ods",
        ".odp",
        ".rtf",
        ".epub",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".webp",
        ".tif",
        ".tiff",
        ".svg",
        ".ico",
        ".heic",
        ".mp3",
        ".wav",
        ".flac",
        ".ogg",
        ".m4a",
        ".mp4",
        ".mkv",
        ".mov",
        ".avi",
        ".webm",
        ".zip",
    ]
)
# Can run code when opened: asked every time.
CODE_TYPES = frozenset(
    [
        ".exe",
        ".com",
        ".bat",
        ".cmd",
        ".ps1",
        ".psm1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".wsf",
        ".wsh",
        ".hta",
        ".scr",
        ".cpl",
        ".msc",
        ".msi",
        ".msp",
        ".lnk",
        ".url",
        ".pif",
        ".reg",
        ".jar",
        ".py",
        ".pyw",
        ".sh",
        ".appref-ms",
        ".application",
        ".gadget",
        ".inf",
        ".sys",
        ".dll",
        ".docm",
        ".dotm",
        ".xlsm",
        ".xltm",
        ".xlam",
        ".pptm",
        ".potm",
        ".ppam",
        ".sldm",
    ]
)
# Shells are for run_command, which always asks and shows the command.
SHELLS = frozenset(["cmd", "powershell", "pwsh", "wt", "bash", "wsl", "sh", "windowsterminal"])
# Windows programs found on PATH, by friendly name.
BUILTIN_APPS = {
    "notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
    "file explorer": "explorer", "explorer": "explorer", "snipping tool": "snippingtool",
}  # fmt: skip


def open_with_default_app(target: str) -> None:
    """Hand ``target`` (a path or URL) to the program registered for it."""
    if sys.platform == "win32":
        os.startfile(target)  # noqa: S606 - the policy checked the target first
    elif sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", target])  # noqa: S603
    else:
        subprocess.Popen(["xdg-open", target])  # noqa: S603, S607


def path_risk(a: dict[str, Any]) -> str | None:
    """A higher risk for what may run code (destructive) or is of an unknown type (sensitive)."""
    if "path" not in a:
        return None
    p = Path(str(a["path"])).expanduser()
    if p.is_dir():
        return None
    ext = p.suffix.lower()
    if ext in CODE_TYPES:
        return "destructive"
    return None if ext in SAFE_TYPES else "sensitive"


def _open_path(a: dict[str, Any]) -> str:
    path = absolute_path(str(a["path"]))
    if not path.exists():
        raise ToolFailed(f"Error: {path} does not exist.")
    open_with_default_app(str(path))
    kind = "folder" if path.is_dir() else "file"
    return f"Opened the {kind} {path} for the user."


def _open_url(a: dict[str, Any]) -> str:
    url = str(a["url"]).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https web addresses can be opened.")
    if not webbrowser.open(url):
        raise ToolFailed("Error: no web browser could be started.")
    return f"Opened {url} in the user's web browser."


def _start_menu_apps() -> dict[str, Path]:
    """Start-menu shortcuts by lower-case name (Windows)."""
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    found: dict[str, Path] = {}
    for root in roots:
        if root.is_dir():
            for lnk in root.rglob("*.lnk"):
                found.setdefault(lnk.stem.lower(), lnk)
    return found


def _launch_app(a: dict[str, Any]) -> str:
    name = str(a["name"]).strip().lower().removesuffix(".exe")
    if not name or any(c in name for c in "\\/:"):
        raise ToolFailed("Error: give the app's name as shown in the Start menu, not a path.")
    if name in SHELLS or name.endswith(" prompt"):
        raise ToolFailed("Error: command shells are not opened as apps; use run_command instead.")
    if name in BUILTIN_APPS and (exe := shutil.which(BUILTIN_APPS[name])):
        subprocess.Popen([exe])  # noqa: S603 - a fixed Windows program
        return f"Started {name}."
    if sys.platform != "win32":
        raise ToolFailed("Error: launching apps by name works on Windows only for now.")
    apps = _start_menu_apps()
    match = apps.get(name) or next(
        (p for n, p in sorted(apps.items()) if name in n and "uninstall" not in n), None
    )
    if match is None:
        close = [n for n in sorted(apps) if any(w in n for w in name.split())][:8]
        hint = f" Similar: {', '.join(close)}." if close else ""
        raise ToolFailed(f"Error: no app called {a['name']!r} in the Start menu.{hint}")
    open_with_default_app(str(match))
    return f"Started {match.stem}."


def app_tools() -> list[Tool]:
    return [
        tool(
            "open_path",
            "Open a file or folder for the user in its usual program (like a double-click), "
            "e.g. a PowerPoint in PowerPoint. Use this when the user asks to open something; "
            "read_file only reads the text.",
            object_schema(["path"], path=text_param("Absolute path of the file or folder.")),
            risk="reversible",
            run=_open_path,
            side_effects=("apps",),
            companion_state="file_management",
            # Treated like a change for the policy: opening hands the file to a program.
            writes=arg_paths("path"),
            risk_for=path_risk,
        ),
        tool(
            "open_url",
            "Open a web page in the user's web browser.",
            object_schema(["url"], url=text_param("http or https address.")),
            risk="sensitive",
            run=_open_url,
            side_effects=("apps", "network"),
            companion_state="tool_use",
            data_egress="the browser sends the address to its website",
        ),
        tool(
            "launch_app",
            "Start an installed app by its Start-menu name, e.g. 'Spotify' or 'Notepad'.",
            object_schema(["name"], name=text_param("The app's name.")),
            risk="sensitive",
            run=_launch_app,
            side_effects=("apps",),
            companion_state="tool_use",
        ),
    ]
