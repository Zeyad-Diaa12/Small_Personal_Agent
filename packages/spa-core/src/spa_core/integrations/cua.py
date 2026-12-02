"""Computer use through cua-driver (ADR-0026, implements ADR-0017).

cua-driver (MIT, trycua/cua) drives Windows apps through UI Automation in the background. SPA
runs it as an MCP server it manages itself, named ``computer``. Its rules:

- **Install:** the user installs it with its own installer; SPA never downloads anything.
- **Privacy:** every cua-driver process SPA starts gets ``PRIVATE_ENV`` (no telemetry, no update
  check). Before each start SPA also turns telemetry off in cua-driver's saved settings and
  confirms it is off; if that cannot be confirmed, computer use does not start.
- **Tools:** only the tools in ``EXPOSED`` reach the model, each with a risk set here and only
  the arguments listed for it. Recording, configuration, updates, sessions, screenshots,
  browser control and app launching never do (apps start through the built-in ``launch_app``,
  which refuses shells). The risk map applies to this managed server only, never to a
  user-configured server.
- **Private windows:** password managers, sign-in and elevation prompts and private browsing
  windows are left out of lists and refused as targets (``private_windows``, ADR-0017 §3).
- **Screenshots:** off. Window snapshots are accessibility trees only, size-capped and clipped
  before the model, the history or the audit log see them (screenshots are never stored).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_model import ToolSpec

from spa_core.config import McpServerSettings
from spa_core.integrations import private_windows
from spa_core.integrations.mcp import ManagedServer
from spa_core.tools.base import Tool, ToolFailed

SERVER = "computer"
MAX_RESULT_CHARS = 6_000
MAX_ELEMENTS, MAX_DEPTH = 400, 16
# Environment for every cua-driver process: no telemetry, no update check (checked 0.28.2).
PRIVATE_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "0"}

_WINDOW = ("pid", "window_id")


@dataclass(frozen=True)
class Exposed:
    risk: str
    description: str
    args: tuple[str, ...]


EXPOSED: dict[str, Exposed] = {
    "list_apps": Exposed("read_only", "List running and installed apps with their pid.", ()),
    "list_windows": Exposed(
        "read_only",
        "List open windows: pid, window_id and title. Start here to find a window.",
        ("pid", "on_screen_only"),
    ),
    "get_window_state": Exposed(
        "read_only",
        "Read a window's controls as a numbered tree. Use a control's number as element_index "
        "in click, type_text and the other actions. Read it again after each change.",
        (*_WINDOW, "query"),
    ),
    "bring_to_front": Exposed("sensitive", "Bring a window to the front.", _WINDOW),
    "click": Exposed(
        "sensitive",
        "Click a control. count 2 double-clicks; button right opens its menu.",
        (*_WINDOW, "element_index", "button", "count"),
    ),
    "scroll": Exposed(
        "sensitive",
        "Scroll a window or a control.",
        (*_WINDOW, "element_index", "direction", "amount", "by"),
    ),
    "type_text": Exposed(
        "sensitive", "Type text into a control.", (*_WINDOW, "element_index", "text")
    ),
    "set_value": Exposed(
        "sensitive", "Set a text field's whole value.", (*_WINDOW, "element_index", "value")
    ),
    "press_key": Exposed(
        "sensitive",
        "Press one key, e.g. return or tab, optionally with modifiers.",
        (*_WINDOW, "element_index", "key", "modifiers"),
    ),
    "hotkey": Exposed("sensitive", "Press a key combination, e.g. ctrl+s.", (*_WINDOW, "keys")),
    "invoke_menu": Exposed(
        "sensitive", "Choose a menu item by its path, e.g. File, Save As.", (*_WINDOW, "path")
    ),
    "set_window_frame": Exposed(
        "sensitive", "Move or resize a window.", (*_WINDOW, "x", "y", "width", "height")
    ),
    "kill_app": Exposed("destructive", "Force-quit an app; unsaved work is lost.", ("pid",)),
}
# Argument descriptions SPA writes itself; the rest keep the first sentence of cua-driver's.
ARG_DOCS = {
    "pid": "Process id, from list_windows.",
    "window_id": "Window id, from list_windows.",
    "element_index": "Control number, from get_window_state.",
    "path": "Menu item names from the top menu down.",
}
MAX_ARG_DOC = 100


class CuaUnavailable(Exception):
    """Computer use cannot start; the message says why, in plain words."""


def _default_paths() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA")
    return [Path(local) / "Programs/Cua/cua-driver/bin/cua-driver.exe"] if local else []


def find_driver() -> Path | None:
    """The installed cua-driver, or None."""
    found = shutil.which("cua-driver")
    if found:
        return Path(found)
    return next((p for p in _default_paths() if p.is_file()), None)


Runner = Callable[[list[str]], str]


def _run(args: list[str]) -> str:
    done = subprocess.run(  # noqa: S603 - the user's installed cua-driver, fixed arguments
        args, capture_output=True, text=True, timeout=30, env=os.environ | PRIVATE_ENV,
        creationflags=0x0800_0000 if sys.platform == "win32" else 0,
    )  # fmt: skip
    return done.stdout + done.stderr


@dataclass
class CuaDriver:
    """The installed cua-driver: version, telemetry, and SPA's view of its tools."""

    exe: Path
    run: Runner = _run
    # The latest snapshot of each window, (pid, window_id) -> snapshot_id. cua-driver needs it
    # with every element_index; SPA adds it so the model only handles element numbers.
    snapshots: dict[tuple[int, int], str] = field(default_factory=dict)

    def version(self) -> str:
        out = self.run([str(self.exe), "--version"]).strip()
        return out.removeprefix("cua-driver").strip() or "unknown"

    def telemetry(self) -> str:
        """``enabled``, ``disabled`` or ``unknown``, as cua-driver reports it."""
        m = re.search(
            r"Telemetry:\s*(enabled|disabled)", self.run([str(self.exe), "telemetry", "status"])
        )
        return m.group(1) if m else "unknown"

    def ensure_private(self) -> None:
        """Turn telemetry off in cua-driver's saved settings too, and confirm it is off."""
        self.run([str(self.exe), "telemetry", "disable"])
        if self.telemetry() != "disabled":
            raise CuaUnavailable(
                "cua-driver's telemetry could not be confirmed off, so computer use stays off. "
                "Run 'cua-driver telemetry disable' and try again."
            )

    def server(self) -> ManagedServer:
        settings = McpServerSettings(name=SERVER, command=str(self.exe), args=["mcp"])
        return ManagedServer(settings, self.adapt, env=PRIVATE_ENV, structured=True)

    def adapt(self, tool: Tool) -> Tool | None:
        """SPA's version of one cua-driver tool, or None to keep it from the model."""
        remote = tool.name.split("__", 1)[-1]
        exposed = EXPOSED.get(remote)
        if exposed is None:
            return None
        inner = tool.run

        def run(args: dict[str, Any]) -> str:
            args = prepare(remote, args)
            reason = private_windows.private_reason(args.get("pid"), args.get("window_id"))
            if reason:
                raise ToolFailed(f"SPA does not read or control this window: {reason}.")
            if "element_index" in args:
                args["snapshot_id"] = self._snapshot(args)
            raw = json.loads(inner(args))  # structured=True, see server()
            out = str(raw.get("text") or "(no result)")
            if remote == "get_window_state":
                self._remember(args, raw.get("structured") or {})
            if remote in ("list_windows", "list_apps"):
                out = private_windows.hide_private_lines(out)
            return clip(out)

        return replace(
            tool,
            spec=ToolSpec(
                tool.name, exposed.description, slim_schema(tool.spec.input_schema, exposed.args)
            ),
            risk=exposed.risk,
            run=run,
            side_effects=("computer",),
            companion_state="computer_use",
            data_egress=None,  # the driver runs on this computer; telemetry and updates are off
            source=SERVER,
        )

    def _remember(self, args: dict[str, Any], structured: dict[str, Any]) -> None:
        snapshot = structured.get("snapshot_id")
        pid = structured.get("pid", args.get("pid"))
        window = structured.get("window_id", args.get("window_id"))
        if isinstance(snapshot, str) and pid is not None and window is not None:
            self.snapshots.pop((int(pid), int(window)), None)  # keep the newest last
            self.snapshots[(int(pid), int(window))] = snapshot

    def _snapshot(self, args: dict[str, Any]) -> str:
        pid, window = args.get("pid"), args.get("window_id")
        found = [
            snap
            for (p, w), snap in self.snapshots.items()
            if p == pid and (window is None or w == window)
        ]
        if not found:
            raise ToolFailed(
                "Read this window with computer__get_window_state first, then use the "
                "element_index it shows."
            )
        return found[-1]


def status() -> dict[str, Any]:
    """What the settings screen shows about computer use."""
    exe = find_driver()
    if exe is None:
        return {"installed": False}
    d = CuaDriver(exe)
    try:
        return {
            "installed": True,
            "path": str(exe),
            "version": d.version(),
            "telemetry": d.telemetry(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": True, "path": str(exe), "error": str(exc)[:200]}


def prepare(remote: str, args: dict[str, Any]) -> dict[str, Any]:
    """Arguments as SPA sends them: only the listed ones, never screenshots, bounded trees."""
    allowed = EXPOSED[remote].args
    args = {k: v for k, v in args.items() if k in allowed}
    if remote == "get_window_state":
        args |= {
            "include_screenshot": False,
            "include_accessibility_tree": True,
            "max_elements": MAX_ELEMENTS,
            "max_depth": MAX_DEPTH,
        }
    return args


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0][:MAX_ARG_DOC]


def _strip_docs(value: Any) -> Any:
    """Nested schema parts without descriptions or formats (they cost context, add little)."""
    if isinstance(value, dict):
        return {k: _strip_docs(v) for k, v in value.items() if k not in ("description", "format")}
    if isinstance(value, list):
        return [_strip_docs(v) for v in value]
    return value


def slim_schema(schema: dict[str, Any], allowed: tuple[str, ...]) -> dict[str, Any]:
    """The input schema with only the allowed arguments, each with a one-line description."""
    props: dict[str, Any] = {}
    for name in allowed:
        prop = (schema.get("properties") or {}).get(name)
        if prop is None:
            continue
        doc = ARG_DOCS.get(name) or _first_sentence(str(prop.get("description", "")))
        props[name] = _strip_docs(prop) | ({"description": doc} if doc else {})
    required = [r for r in schema.get("required") or [] if r in props]
    return {"type": "object", "properties": props, "required": required}


def clip(text: str) -> str:
    """cua-driver answers in short text over MCP; long answers are cut to fit the context."""
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + f"\n... [{len(text) - MAX_RESULT_CHARS} characters cut]"
