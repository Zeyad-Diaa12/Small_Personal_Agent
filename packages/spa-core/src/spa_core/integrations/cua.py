"""Computer use through cua-driver (ADR-0026, ADR-0029, ADR-0039; implements ADR-0017).

cua-driver (MIT, trycua/cua) drives Windows apps through UI Automation in the background. SPA
runs it as an MCP server it manages itself, named ``computer``. Its rules:

- **Install:** the Windows installer bundles a pinned, signature-checked copy (ADR-0039), which
  SPA uses first; otherwise a copy the user installed. SPA never downloads or updates it.
- **Privacy:** every cua-driver process SPA starts gets ``PRIVATE_ENV`` (no telemetry, no update
  check). Before each start SPA also turns telemetry off in cua-driver's saved settings and
  confirms it is off; if that cannot be confirmed, computer use does not start.
- **Tools:** every tool is offered (``cua_tools.OFFERS``) with a risk, a short description and
  the arguments that matter, except those in ``HELD_BACK`` (settings, updates, installs,
  recording). Only the core ones are sent each step; the model loads others with
  ``find_tools``. The risk map applies to this managed server only, never to a user's server.
- **Private windows:** password managers, sign-in and elevation prompts and private browsing
  windows are left out of lists and refused as targets, by id or by name (``private_windows``,
  ADR-0017 §3); a full-screen capture is refused while one is on screen.
- **Screenshots:** never saved. Window reads are accessibility trees, size-capped and clipped;
  images go only to a model that can see them, and never into the history or the logs.
- **Grounding** (ADR-0035): a control can be named by its label as well as its number; each
  action says which control it hit and what changed in the window; the window read last is the
  default; screenshot points are accepted only for a screenshot the model has seen.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from spa_model import Image, ToolSpec

from spa_core.config import McpServerSettings
from spa_core.integrations import code_hosts, local_apps, private_windows, win32_ui
from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations.cua_tools import ELEMENT_TOOLS, HELD_BACK, HIDDEN_ARGS, OFFERS, Offer
from spa_core.integrations.mcp import ManagedServer
from spa_core.tools.base import Tool, ToolFailed, ToolText

SERVER = "computer"
MAX_RESULT_CHARS = 6_000
MAX_ELEMENTS, MAX_DEPTH = 400, 16
# Environment for every cua-driver process: no telemetry, no update check (checked 0.28, 0.71).
PRIVATE_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "0"}
# What a run_steps step may be: the driver's own action tools, plus the reads it allows as the
# last step. Anything else is refused by SPA, whatever the driver would accept.
STEP_TOOLS = frozenset(
    {
        "click", "double_click", "right_click", "set_value", "type_text", "press_key", "hotkey",
        "scroll", "drag", "move_cursor", "get_window_state", "zoom",
    }
)  # fmt: skip
STEP_KEYS = frozenset({"tool", "args", "wait_for", "expect", "timeout_ms"})
# Largest side of a screenshot SPA asks for: about 1,200 image tokens for Qwen-VL-style models.
MAX_IMAGE_SIDE = 1280
# Tools that act in one window: without pid and window_id they use the window read last.
WINDOW_TOOLS = ELEMENT_TOOLS | {"get_window_state", "invoke_menu", "drag", "zoom"}
# Actions that report what they hit and what changed (ADR-0035 §2).
REPORTED = (ELEMENT_TOOLS | {"invoke_menu", "drag"}) - {"get_window_state"}
VERBS = {
    "click": "Clicked", "double_click": "Double-clicked", "right_click": "Right-clicked",
    "type_text": "Typed into", "set_value": "Set the value of", "press_key": "Pressed a key in",
    "hotkey": "Pressed keys in", "scroll": "Scrolled", "invoke_menu": "Chose a menu item in",
    "drag": "Dragged in",
}  # fmt: skip
# Screenshot points (ADR-0035 §4).
COORDS = ("x", "y", "from_x", "from_y", "to_x", "to_y")
# Seconds a driver call may take. A dialog that an accessibility Invoke opened keeps the call,
# and every later one, waiting until it closes; then SPA starts the driver again (ADR-0038).
CALL_SECONDS = 20.0
# How a click went in, for its report (ADR-0038).
SPACE = " (pressed with Space)"
# Rows of classic Win32 controls that accessibility does not choose, by role: the window
# classes that hold them (ADR-0038).
CLASSIC = {"TabItem": ("SYSTABCONTROL32",), "ListItem": ("LISTBOX",)}
# Keyboard actions, which go to a window's focused control (ADR-0038).
KEYS = ("type_text", "press_key", "hotkey")
RENUMBERED = "\nControls were renumbered; use labels, or read the window for numbers."
FRONT = " (with a real click, the window in front for a moment)"
IN_FRONT = " (sent with the window in front for a moment)"
# The driver's answer when it cannot reach a window without bringing it forward.
NO_ROUTE = "no background route"

# Argument descriptions SPA writes itself; the rest keep the first sentence of cua-driver's.
ARG_DOCS = {
    "pid": "Process id, from list_windows. Leave out to use the window you read last.",
    "window_id": "Window id, from list_windows. Leave out to use the window you read last.",
    "element_index": "Control number [N], from get_window_state.",
    "label": 'The control\'s name as the window read shows it in quotes, e.g. "Seven" or "Save".',
    "x": "Pixels from the left of the window's screenshot (only after you looked at it).",
    "y": "Pixels from the top of the window's screenshot (only after you looked at it).",
    "path": "Menu item names from the top menu down.",
    "steps": (
        'Actions in order, e.g. {"click": {"app": "Notepad", "role": "button", "name": "Save"}} '
        'or {"click": {"pid": 1, "window_id": 2, "element_index": 5}}.'
    ),
    "observe": "Pass {} to read what changed after the steps.",
    "include_screenshot": (
        "true to also see a screenshot of the window, when SPA can see images (about 1,200 "
        "tokens). Then zoom can enlarge part of it."
    ),
}
MAX_ARG_DOC = 100
MAX_FALLBACK_DOC = 160


class CuaUnavailable(Exception):
    """Computer use cannot start; the message says why, in plain words."""


def _default_paths() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA")
    return [Path(local) / "Programs/Cua/cua-driver/bin/cua-driver.exe"] if local else []


def bundled_driver() -> Path | None:
    """The cua-driver the installer brought (ADR-0039), as the desktop app names it."""
    named = os.environ.get("SPA_BUNDLED_CUA_DRIVER", "")
    return Path(named) if named else None


def find_driver() -> Path | None:
    """The installer's own cua-driver (ADR-0039), else the one the user installed, or None."""
    bundled = bundled_driver()
    if bundled is not None and bundled.is_file():
        return bundled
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
    # The latest snapshot of each window, (pid, window_id) -> snapshot_id. Element actions need
    # it; SPA adds it so the model only handles control numbers.
    snapshots: dict[tuple[int, int], str] = field(default_factory=dict)
    # Tools this driver has that SPA keeps from the model, with the reason (for Settings).
    held_back: dict[str, str] = field(default_factory=dict)
    # Whether the model can see images now (ADR-0030). Without vision no screenshot is taken.
    vision: Callable[[], bool] = lambda: False
    # The user's own local apps (Settings > Computer use): typing into them is not sending.
    local_apps: Callable[[], list[str]] = lambda: []
    # What SPA knows of each window's latest read (ADR-0035), and the window read last.
    views: dict[tuple[int, int], grounding.View] = field(default_factory=dict)
    last: tuple[int, int] | None = None
    # Seconds an action is given to show its effect before SPA reads what changed.
    settle: float = 0.25
    # Whether SPA may bring a window forward for a click it ignores in the background (ADR-0038,
    # Settings > Computer use).
    foreground: Callable[[], bool] = lambda: True
    # Starts the driver again after a call hangs (McpManager.restart); True when it is back.
    on_hang: Callable[[], bool] | None = None
    # The driver's own window read, used for the read after an action.
    _read: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    # The driver's own press_key: a button is pressed with Space (ADR-0038).
    _press: Callable[[dict[str, Any]], str] | None = field(default=None, repr=False)
    # Buttons where Space showed no change: the next click on them is a normal click.
    _no_space: set[tuple[int, int, str]] = field(default_factory=set, repr=False)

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
        # No cursor overlay: it glided to where the driver guessed a control was while the
        # input went to the control itself, which looked like missed clicks (2026-12-05).
        settings = McpServerSettings(
            name=SERVER, command=str(self.exe), args=["mcp", "--no-overlay"]
        )
        return ManagedServer(
            settings, self.adapt, env=PRIVATE_ENV, structured=True, timeout=CALL_SECONDS
        )

    def adapt(self, tool: Tool) -> Tool | None:
        """SPA's version of one cua-driver tool, or None to keep it from the model."""
        remote = tool.name.split("__", 1)[-1]
        if remote in HELD_BACK:
            self.held_back[remote] = HELD_BACK[remote]
            return None
        offer = OFFERS.get(remote) or _unknown(tool.spec.description)
        schema = tool.spec.input_schema
        driver_props = set(schema.get("properties") or {})
        uses_token = "element_token" in driver_props
        inner = tool.run
        if remote == "get_window_state":
            self._read = inner
        if remote == "press_key":
            self._press = inner

        def run(args: dict[str, Any]) -> str:
            args = prepare(remote, args, offer, driver_props, look=self.vision())
            if remote in WINDOW_TOOLS:
                self._default_window(args)
            how = self._to_waiting(remote, args)
            reason = _private_target(remote, args)
            if reason:
                raise ToolFailed(f"SPA does not read or control this: {reason}.")
            if remote == "get_desktop_state" and not self.vision():
                raise ToolFailed(
                    "This model cannot see images, so it cannot see the screen. Tell the user, "
                    "and offer to list the open windows (computer__list_windows) or read one "
                    "window's text (computer__get_window_state). A model that can see images "
                    "is set up in Settings > Model."
                )
            self._point(remote, args, driver_props)
            hit: tuple[grounding.Row | None, str] = (None, "")
            if remote in ELEMENT_TOOLS:
                hit = self._resolve(args, uses_token, remote)
            named = ("element_token", "element_index", *COORDS)
            if remote == "set_value" and not any(args.get(k) is not None for k in named):
                raise ToolFailed(self._name_a_field(args))
            if remote == "run_steps":
                # Steps may name a control by its number too; run_steps came with tokens.
                for _, target in _step_actions(args):
                    if "element_index" in target:
                        self._address(target, True, args)
            if remote == "click":
                how = self._delivery(args, hit[0], driver_props)
            try:
                pressed = self._space(args, hit[0]) if remote == "click" and not how else None
                # structured=True, see server()
                raw = pressed or json.loads(self._in_front(inner, args, driver_props))
            except Exception as exc:
                if "timed out" not in str(exc).lower():
                    raise
                return ToolText(self._hung(remote, args, hit))
            out = str(raw.get("text") or "(no result)")
            if pressed:
                how = SPACE
            elif not how and args.get("delivery_mode") == "foreground":
                how = IN_FRONT
            if remote == "get_window_state":
                shot = bool(_images(raw.get("images")))
                structured = raw.get("structured") or {}
                out = self._remember(args, structured, out, shot)
                if _not_answering(out, structured):
                    out += "\n\n" + self._waiting(args)
            elif remote in REPORTED:
                out = self._report(remote, args, hit, out, how)
                if remote == "click" and hit[0] is not None:
                    out = self._after_click(args, hit[0], driver_props, out, inner, how)
            if remote == "list_windows" and isinstance(args.get("app"), str) and NONE_FOUND in out:
                out = _windows_named(args["app"], json.loads(inner({})).get("text") or "") or out
            if remote in ("list_windows", "list_apps", "get_accessibility_tree"):
                out = private_windows.hide_private_lines(out)
            return ToolText(clip(out), _images(raw.get("images")))

        keep = _model_args(remote, offer, driver_props)
        spec_schema = slim_schema(schema, keep)
        if remote in ELEMENT_TOOLS and "element_index" in keep:
            spec_schema["properties"]["element_index"] = {
                "type": "integer", "description": ARG_DOCS["element_index"],
            }  # fmt: skip
        if remote in ELEMENT_TOOLS and "label" in keep:
            spec_schema["properties"]["label"] = {
                "type": "string",
                "description": ARG_DOCS["label"],
            }
            props = spec_schema["properties"]  # in the offer's order: label before the number
            spec_schema["properties"] = {k: props[k] for k in keep if k in props}
        if remote in WINDOW_TOOLS:  # SPA fills in the window read last (ADR-0035 §3)
            spec_schema["required"] = [
                r for r in spec_schema["required"] if r not in ("pid", "window_id")
            ]
        return replace(
            tool,
            spec=ToolSpec(tool.name, offer.description, spec_schema),
            risk=offer.risk,
            run=run,
            side_effects=("computer",),
            companion_state="computer_use",
            data_egress=None,  # the driver runs on this computer; telemetry and updates are off
            source=SERVER,
            deferred=not offer.core,
            group=offer.group,
            executes=_executes(remote),
            sends=_sends(remote, self.local_apps),
            sends_to=_sends_to(remote, self.local_apps),
            reads=_reads(remote),
            writes=_writes(remote),
            supersedes=_supersedes(remote),
        )

    def _remember(
        self, args: dict[str, Any], structured: dict[str, Any], text: str = "", shot: bool = False
    ) -> str:
        """Keep a window read's snapshot and rows; returns the text for the model, with a note
        when the window shows too few controls to work with as text (ADR-0035 §4)."""
        snapshot = structured.get("snapshot_id")
        pid = structured.get("pid", args.get("pid"))
        window = structured.get("window_id", args.get("window_id"))
        if not (isinstance(snapshot, str) and pid is not None and window is not None):
            return text
        key = (int(pid), int(window))
        self.snapshots.pop(key, None)  # keep the newest last
        self.snapshots[key] = snapshot
        capture = structured.get("capture_id")
        view = grounding.View(
            snapshot,
            grounding.parse_tree(text),
            query=args.get("query") if isinstance(args.get("query"), str) else None,
            max_elements=_int(args.get("max_elements")),
            capture_id=capture if shot and isinstance(capture, str) else None,
            texts=grounding.texts(text),
        )
        self.views.pop(key, None)
        self.views[key] = view
        self.last = key
        if view.query is None and grounding.few_controls(view.rows) and not shot:
            text += "\n\n" + (
                "Few controls here can be read as text. To see the window, read it again with "
                "include_screenshot: true, then click a point x, y of that screenshot."
                if self.vision()
                else "Few controls here can be read as text. Working inside this window needs "
                "a model that can see screenshots (Settings > Model)."
            )
        return text

    def _default_window(self, args: dict[str, Any]) -> None:
        """No window given: the window read last; a pid alone: that app's window read last."""
        pid, window = _int(args.get("pid")), _int(args.get("window_id"))
        if pid is None and window is None and self.last is not None:
            args["pid"], args["window_id"] = self.last
        elif pid is not None and window is None:
            mine = [w for (p, w) in self.views if p == pid]
            if mine:
                args["window_id"] = mine[-1]
        elif pid is None and window is not None:
            owners = [p for (p, w) in self.views if w == window]
            if owners:
                args["pid"] = owners[-1]

    def _view(self, args: dict[str, Any]) -> grounding.View | None:
        key = (_int(args.get("pid")), _int(args.get("window_id")))
        return self.views.get(key)  # type: ignore[arg-type]

    def _name_a_field(self, args: dict[str, Any]) -> str:
        """set_value without a control: the driver only says it needs a target, and a small
        model then repeats the call, so SPA names the fields it could mean (ADR-0038)."""
        view = self._view(args)
        fields = [r for r in (view.rows if view else {}).values() if r.role in grounding.TYPED]
        if not fields:
            return "set_value needs the field to set: read the window, then give its label."
        shown = ", ".join(f"label '{r.name}'" if r.name else r.describe() for r in fields[:8])
        return f"set_value needs the field to set; this window has: {shown}."

    @staticmethod
    def _field(rows: dict[int, grounding.Row], label: str) -> tuple[grounding.Row, str]:
        """The field a typing action's label names. Only fields count: "prompt" matched just a
        "Send prompt" button in a chat app and the text went there (reported 2026-12-05). A
        label no field has means the window's only field, said so; with several, they are
        named."""
        fields = {i: r for i, r in rows.items() if r.role in grounding.TYPED}
        try:
            return grounding.find_label(fields, label, grounding.TYPED), ""
        except ToolFailed as e:
            if not str(e).startswith("No control"):
                raise
        usable = [r for r in fields.values() if r.enabled]
        if len(usable) == 1:
            return usable[0], f" (no field is labelled '{label}'; this is the window's only one)"
        named = ", ".join(f"'{r.name}'" if r.name else r.describe() for r in usable[:8])
        raise ToolFailed(
            f"No text field is labelled '{label}'. "
            + (f"The fields here: {named}." if usable else "This window has no text field.")
        )

    def _resolve(
        self, args: dict[str, Any], uses_token: bool, remote: str = ""
    ) -> tuple[grounding.Row | None, str]:
        """The control an action names, by label or by number (ADR-0035 §1), addressed for the
        driver. A label that matches exactly one control wins over a number that disagrees."""
        label = args.pop("label", None)
        index = _int(args.get("element_index"))
        if not (isinstance(label, str) and label.strip()) and index is None:
            return None, ""
        self._snapshot(args)  # not read yet: "read this window first"
        view = self._view(args)
        rows = view.rows if view else {}
        row, note = None, ""
        if isinstance(label, str) and label.strip():
            if not rows and index is None:
                raise ToolFailed(
                    "Read this window again with computer__get_window_state: its controls "
                    "changed since the last read."
                )
            typed = remote in ("type_text", "set_value")
            try:
                if typed:
                    row, note = self._field(rows, label)
                else:
                    row = grounding.find_label(rows, label, grounding.PRESSED)
            except ToolFailed:
                if index is None:
                    raise
        if row is not None and index is not None and row.index != index:
            note = f" (you gave [{index}], but the label '{label}' is [{row.index}])"
        chosen = row.index if row is not None else index
        args["element_index"] = chosen
        self._address(args, uses_token)
        return (row or rows.get(chosen if chosen is not None else -1)), note

    def _point(self, remote: str, args: dict[str, Any], driver_props: set[str]) -> None:
        """Screenshot points only for a screenshot the model has seen, tied to it by its
        capture id, which the driver accepts once (ADR-0035 §4). A control named as well wins."""
        given = [k for k in COORDS if k in args]
        if not given:
            return
        if "element_index" in args or "label" in args:
            for k in given:
                del args[k]
            return
        if not self.vision():
            raise ToolFailed(
                "Clicking a point needs a model that can see screenshots (Settings > Model). "
                "Name the control with label or element_index instead."
            )
        view = self._view(args)
        if view is None or not view.capture_id:
            raise ToolFailed(
                "Look at the window first: computer__get_window_state with include_screenshot "
                "true, then use x and y from that screenshot. Look again after each point click."
            )
        if "capture_id" in driver_props:
            args["capture_id"] = view.capture_id
        view.capture_id = None

    def _delivery(self, args: dict[str, Any], row: grounding.Row | None, props: set[str]) -> str:
        """How a click goes in (ADR-0038). Classic Win32 controls (WinForms uses them too) are
        not chosen by accessibility: a tab's header looks chosen but its page stays, and a later
        real click on it does nothing; a list item is not selected at all. So their tabs and
        items get a real click, in front, from the start."""
        classes = CLASSIC.get(row.role) if row is not None else None
        if not classes or "delivery_mode" not in props:
            return ""
        window = _int(args.get("window_id"))
        if window is None or not win32_ui.has_class(window, *classes):
            return ""
        if not self.foreground():
            raise ToolFailed(
                "This control responds only to a real click, which brings the window forward "
                "for a moment, and that is off in Settings > Computer use. Tell the user."
            )
        args["delivery_mode"] = "foreground"
        return FRONT

    def _in_front(
        self, inner: Callable[[dict[str, Any]], str], args: dict[str, Any], props: set[str]
    ) -> str:
        """Send an action; when the driver has no background route into the window (Electron
        apps such as VS Code), send it again once with the window in front. Only SPA chooses
        how input goes in, so a small model would retry the same call until its steps ran out
        (ADR-0038 note, 2026-12-05)."""
        try:
            return inner(args)
        except Exception as exc:
            if (
                NO_ROUTE not in str(exc).lower()
                or "delivery_mode" not in props
                or args.get("delivery_mode") == "foreground"
            ):
                raise
            if not self.foreground():
                raise ToolFailed(
                    "This app takes input only with its window in front for a moment, and that "
                    "is off in Settings > Computer use. Tell the user."
                ) from exc
        args["delivery_mode"] = "foreground"
        return inner(args)

    def _to_waiting(self, remote: str, args: dict[str, Any]) -> str:
        """Keys sent to a window that a dialog of the same app has disabled go to that dialog:
        the main window cannot take them, and a small model keeps naming it (the Test Pad's
        Save As, 2026-12-04, ADR-0038)."""
        if remote not in KEYS or any(k in args for k in ("element_token", "element_index")):
            return ""
        window = _int(args.get("window_id"))
        waiting = win32_ui.waiting_over(window) if window is not None else None
        if waiting is None:
            return ""
        args["window_id"] = waiting[0]
        self.last = (_int(args.get("pid")) or 0, waiting[0])
        return f" (sent to the window '{waiting[1]}', which waits for an answer)"

    def _space(self, args: dict[str, Any], row: grounding.Row | None) -> dict[str, Any] | None:
        """A button pressed with Space instead of an accessibility Invoke, which waits for
        whatever the button opens: a dialog it opens keeps the driver busy until it closes
        (ADR-0038). None (click as usual) when Space has no route to the button or showed no
        change on it before."""
        if (
            self._press is None
            or row is None
            or row.role != "Button"
            or not isinstance(args.get("element_token"), str)
            or any(k in args for k in ("count", "button", "modifier", "delivery_mode", *COORDS))
            or self._button_key(args, row) in self._no_space
        ):
            return None
        try:
            raw = json.loads(self._press({"key": "space", "element_token": args["element_token"]}))
        except Exception:  # no keyboard route (no window handle): a normal click
            return None
        return raw if isinstance(raw, dict) else None

    @staticmethod
    def _button_key(args: dict[str, Any], row: grounding.Row) -> tuple[int, int, str]:
        pid, window = _int(args.get("pid")) or 0, _int(args.get("window_id")) or 0
        return pid, window, f"{row.role}|{row.name}|{row.ident}"

    def _after_click(
        self,
        args: dict[str, Any],
        row: grounding.Row,
        props: set[str],
        out: str,
        inner: Callable[[dict[str, Any]], str],
        how: str,
    ) -> str:
        """A click that changed nothing: a button pressed with Space is clicked the usual way
        next time; a tab is clicked again in front, once, when that is allowed (ADR-0038)."""
        if grounding.NO_CHANGE not in out:
            return out
        opened = self._opened(args)
        if opened:  # the window waits behind a dialog the click opened, so it looks unchanged
            return out.split(grounding.NO_CHANGE, 1)[0] + opened
        if how == SPACE:
            self._no_space.add(self._button_key(args, row))
            return out + "\nIf it should have done something, click it again."
        if row.role != "TabItem" or how or "delivery_mode" not in props or not self.foreground():
            return out
        snapshot = self.snapshots.get(
            (_int(args.get("pid")) or 0, _int(args.get("window_id")) or 0)
        )
        if snapshot is None:
            return out
        again = {k: v for k, v in args.items() if k != "element_token"}
        again |= {"element_token": f"{snapshot}:{row.index}", "delivery_mode": "foreground"}
        try:
            inner(again)
        except Exception:
            return out
        return self._report("click", again, (row, ""), "", FRONT)

    def _hung(
        self, remote: str, args: dict[str, Any], hit: tuple[grounding.Row | None, str]
    ) -> str:
        """The driver did not answer: the app is most likely showing a dialog that keeps the
        driver's call waiting. Start the driver again and say what is waiting (ADR-0038)."""
        row = hit[0]
        what = row.describe() if row is not None else "the window"
        back = bool(self.on_hang and self.on_hang())
        self.snapshots.clear()  # a new driver knows none of the old reads
        self.views.clear()
        self.last = None
        verb = "Read" if remote == "get_window_state" else VERBS.get(remote, "Acted in")
        text = (
            f"{verb} {what}, but the app did not answer for {int(CALL_SECONDS)} seconds. It is "
            "most likely showing a window that waits for an answer.\n" + self._waiting(args)
        )
        if not back:
            text += "\nComputer use could not start again; tell the user."
        return text

    def _opened(self, args: dict[str, Any]) -> str:
        """The window an action opened that now waits for an answer (a message box, Save As),
        or "". It becomes the window actions go to."""
        pid, window = _int(args.get("pid")), _int(args.get("window_id"))
        waiting = win32_ui.waiting_over(window) if window is not None else None
        if pid is None or waiting is None:
            return ""
        hwnd, title = waiting
        self.last = (pid, hwnd)
        if private_windows.private_reason(pid, hwnd):
            return "A private window opened (a sign-in or password prompt). Tell the user."
        return (
            f"It opened the window '{title}' (window_id {hwnd}), which waits for an answer. "
            "Read it with get_window_state and answer it there."
        )

    def _waiting(self, args: dict[str, Any]) -> str:
        """A window of this app that waits for an answer, as the window manager shows it, with
        how to answer it by keys. It becomes the window actions go to."""
        pid, window = _int(args.get("pid")), _int(args.get("window_id"))
        if pid is None:
            return "Find its window with list_windows."
        others = [(h, t) for h, t in win32_ui.windows_of(pid) if h != window]
        if not others:
            return "Its window does not answer right now. Wait a moment, then read it again."
        hwnd, title = others[0]  # the frontmost
        self.last = (pid, hwnd)
        if private_windows.private_reason(pid, hwnd):
            return "A private window opened (a sign-in or password prompt). Tell the user."
        shown = [f"- {c.describe()}" for c in win32_ui.controls(hwnd)]
        head = (
            f"The window '{title}' (window_id {hwnd}) is open and waiting. Its controls cannot "
            "be read one by one while it waits"
        )
        body = (":\n" + "\n".join(shown)) if shown else ", and it shows no controls SPA can name."
        return (
            head + body + "\nAnswer it with keys, in this window: type_text types into the field "
            "that has the focus, press_key with key tab moves to the next control, return "
            "presses the default button, escape cancels. Then read the main window again."
        )

    def _report(
        self,
        remote: str,
        args: dict[str, Any],
        hit: tuple[grounding.Row | None, str],
        out: str,
        how: str = "",
    ) -> str:
        """What the action hit and what changed in the window (ADR-0035 §2)."""
        row, note = hit
        if row is not None:
            what = row.describe()
        elif any(k in args for k in COORDS):
            what = "a point of the window's screenshot"
        else:
            what = "the window"
        head = f"{VERBS.get(remote, 'Acted in')} {what}{how}.{note}"
        first = out.strip().splitlines()[0] if out.strip() else ""
        if first and not first.startswith("Sent") and "Performed" not in first:
            head += f" Driver: {first[:200]}"
        return head + "\n" + self._changes(args)

    def _changes(self, args: dict[str, Any]) -> str:
        """Read the window again as a diff against its latest read, and keep the new rows."""
        key = (_int(args.get("pid")), _int(args.get("window_id")))
        view = self.views.get(key)  # type: ignore[arg-type]
        if self._read is None or view is None or None in key:
            return "Read the window to see what changed."
        if self.settle:
            time.sleep(self.settle)
        query = {"query": view.query} if view.query else {}
        read = {
            "pid": key[0], "window_id": key[1], "since": view.snapshot,
            "include_screenshot": False, "include_accessibility_tree": True,
            "max_elements": view.max_elements or MAX_ELEMENTS, "max_depth": MAX_DEPTH, **query,
        }  # fmt: skip
        try:
            structured, text = self._reread(key, view, read)
            if structured is None:
                return "Read the window to see what changed."
            status = structured.get("since_status")
            if status == "no_change":  # rows and numbers stay as they were
                return grounding.report([])
            if status != "diff":  # the driver fell back to a full read
                # SPA compares the two reads itself, so the model still learns what the action
                # did (a status line, a row gone) without another read (ADR-0038).
                return self._compared(view, text)
            lines = grounding.diff_lines(text)
            if "reindexed" in text:
                # Rows were renumbered: read the whole window once more, so labels and numbers
                # match it again.
                read = {k: v for k, v in read.items() if k != "since"}
                structured, full = self._reread(key, view, read)
                view.rows = grounding.parse_tree(full) if structured is not None else {}
                view.texts = grounding.texts(full) if structured is not None else view.texts
                return grounding.report(lines) + RENUMBERED
        except Exception:  # the action itself went through; say so and go on
            return "SPA could not read the window after this action; read it to check."
        view.rows = grounding.apply_diff(view.rows, lines)
        view.texts += tuple(grounding.texts("\n".join(f"- {x[2:]}" for x in lines)))
        return grounding.report(lines)

    @staticmethod
    def _compared(view: grounding.View, tree: str) -> str:
        new_rows, new_texts = grounding.parse_tree(tree), grounding.texts(tree)
        if view.rows and not new_rows:  # an empty or unreadable read says nothing about the window
            view.rows, view.texts = {}, ()
            return "SPA could not read the window after this action; read it to check."
        lines = grounding.compare(view.rows, new_rows, view.texts, new_texts)
        view.rows, view.texts = new_rows, new_texts
        if not lines:
            return "The window changed a lot; read it again to see it."
        return grounding.report(lines) + RENUMBERED

    def _reread(
        self, key: tuple[Any, Any], view: grounding.View, read: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """One window read for SPA itself: keeps its snapshot; (structured, text)."""
        if self._read is None:
            return None, ""
        raw = json.loads(self._read(read))
        structured = raw.get("structured") or {}
        snapshot = structured.get("snapshot_id")
        if not isinstance(snapshot, str):
            return None, ""
        self.snapshots.pop(key, None)
        self.snapshots[key] = snapshot
        view.snapshot = snapshot
        return structured, str(raw.get("text") or "")

    def _address(
        self, target: dict[str, Any], uses_token: bool, outer: dict[str, Any] | None = None
    ) -> None:
        """Turn the model's ``element_index`` into what the driver takes: an element token
        (0.71+) or the index plus the window's newest snapshot id. ``outer`` gives the window
        when a run_steps step names none."""
        where = {k: target.get(k, (outer or {}).get(k)) for k in ("pid", "window_id")}
        snapshot = self._snapshot(where)
        index = target.pop("element_index")
        if uses_token:
            target["element_token"] = f"{snapshot}:{index}"
        else:
            target |= {"element_index": index, "snapshot_id": snapshot}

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


def _not_answering(text: str, structured: dict[str, Any]) -> bool:
    """A window read the app did not answer (its accessibility provider is waiting)."""
    timed_out = structured.get("truncation_reason") == "timeout"
    return "did not answer" in text or (timed_out and not structured.get("element_count"))


def _unknown(description: str) -> Offer:
    """A tool SPA has no entry for (a newer driver): deferred, risk unknown, its own words."""
    first = re.split(r"(?<=[.!?])\s", description.strip(), maxsplit=1)[0][:MAX_FALLBACK_DOC]
    return Offer("unknown", first or "A cua-driver tool.", "other")


def _model_args(remote: str, offer: Offer, driver_props: set[str]) -> tuple[str, ...]:
    """The arguments the model sees: the offer's list (or all the driver's, minus hidden ones),
    with ``element_index`` standing in for the driver's element token."""
    wanted = offer.args if offer.args is not None else tuple(sorted(driver_props - HIDDEN_ARGS))
    present = driver_props | ({"element_index", "label"} if remote in ELEMENT_TOOLS else set())
    return tuple(a for a in wanted if a in present)


def _private_target(remote: str, args: dict[str, Any]) -> str | None:
    """Why the call would touch a private window or app (by id or by name), or None."""
    if remote == "get_desktop_state":
        return private_windows.private_on_screen()
    targets: list[dict[str, Any]] = [args]
    for step in args.get("steps") or []:
        if isinstance(step, dict):
            targets.append(step)
    targets += [t for _, t in _step_actions(args)]
    for t in targets:
        reason = private_windows.private_reason(_int(t.get("pid")), _int(t.get("window_id")))
        if reason:
            return reason
        # ``name`` is a window or app, except for launch_app and for a control selector (with
        # ``role``), where it names a program to start or a button ("Sign in" is fine to click).
        named = remote != "launch_app" and "role" not in t
        for key in ("app", "window", "name") if named else ("app", "window"):
            value = t.get(key)
            if isinstance(value, str) and private_windows.is_private_target(value):
                return f"'{value}' is a password manager, a sign-in prompt or a private window"
    return None


NONE_FOUND = "Found 0 window(s)"
_WINDOW_LINE = re.compile(r'^- (?P<exe>.+?) \(pid \d+\) "(?P<title>.*)" \[window_id: \d+\]')


def _windows_named(name: str, listing: str) -> str | None:
    """Windows whose app or title matches ``name``, from an unfiltered list_windows. Store apps
    such as Calculator show their window under ApplicationFrameHost, so an app filter by the
    name the user knows finds nothing."""
    wanted = name.strip().lower().removesuffix(".exe")
    hits = []
    for line in listing.splitlines():
        m = _WINDOW_LINE.match(line.strip())
        if not m or not wanted:
            continue
        exe, title = m["exe"].lower(), m["title"].lower()
        if wanted in exe or wanted in title or (len(title) > 2 and title in wanted):
            hits.append(line)
    if not hits:
        return None
    return (
        f"No app is named '{name}', but these windows match it by title (some apps show their "
        "window under another program):\n" + "\n".join(hits)
    )


def _images(raw: Any) -> tuple[Image, ...]:
    """Images from the MCP result (base64 PNG or JPEG). Anything else is dropped."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        mime = str(item.get("mime") or "") if isinstance(item, dict) else ""
        if mime in ("image/png", "image/jpeg", "image/webp"):
            try:
                out.append(Image(mime, base64.b64decode(item.get("data") or "", validate=True)))
            except (ValueError, TypeError):
                continue
    return tuple(out)


def _step_actions(args: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(tool, its arguments) for each run_steps step, in the driver's three forms:
    ``{"tool": t, "args": {...}}``, ``{"tool": t, <arguments beside it>}`` and ``{t: {...}}``.
    The arguments are the step's own dict, so changes reach the driver. A step that is only a
    check has tool ``""``; a step naming several actions gets them joined with ``+``."""
    found: list[tuple[str, dict[str, Any]]] = []
    for step in args.get("steps") or []:
        if not isinstance(step, dict):
            found.append(("?", {}))
            continue
        if "tool" in step:
            inner = step.get("args")
            found.append((str(step["tool"]), inner if isinstance(inner, dict) else step))
            continue
        actions = [k for k in step if k not in STEP_KEYS]
        inner = step.get(actions[0]) if len(actions) == 1 else None
        found.append(("+".join(actions), inner if isinstance(inner, dict) else {}))
    return found


def _runs_code(tool: str, t: dict[str, Any], outer: dict[str, Any]) -> bool:
    """Whether keyboard input or a double-click goes to a program that runs it (code_hosts)."""
    if tool not in code_hosts.INPUT_TOOLS:
        return False
    if tool in ("hotkey", "press_key") and code_hosts.launcher_chord(t.get("keys", t.get("key"))):
        return True
    if code_hosts.names_code_host(
        t.get("app"), t.get("window"), outer.get("app"), outer.get("window")
    ):
        return True
    pid = _int(t.get("pid", outer.get("pid")))
    window = _int(t.get("window_id", outer.get("window_id")))
    return code_hosts.window_runs_code(pid, window)


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _typed_into(remote: str, args: dict[str, Any], extra: list[str]) -> list[str]:
    """The apps this call types into that are not local ("" = an app SPA cannot identify)."""
    actions = _step_actions(args) if remote == "run_steps" else [(remote, args)]
    outer = args if remote == "run_steps" else {}
    targets = local_apps.typing_targets(actions, outer, extra)
    return [a for a in targets if not local_apps.is_local(a, extra)]


def _sends(
    remote: str, extra: Callable[[], list[str]] = lambda: []
) -> Callable[[dict[str, Any]], bool]:
    """Calls that send data off the computer (ADR-0027 notes): opening a web address in an
    app, and typing into any app that is not local (local_apps). The driver itself
    sends nothing; telemetry and updates are off."""
    if remote == "launch_app":
        return lambda a: any(
            str(u).lower().startswith(("http://", "https://")) for u in a.get("urls") or []
        )
    if remote in local_apps.TYPING_TOOLS or remote == "run_steps":
        return lambda a: bool(_typed_into(remote, a, extra()))
    return lambda a: False


def _sends_to(
    remote: str, extra: Callable[[], list[str]] = lambda: []
) -> Callable[[dict[str, Any]], str | None]:
    """The one identified app a call types into, which the user may allow for the task."""
    if remote not in local_apps.TYPING_TOOLS and remote != "run_steps":
        return lambda a: None

    def one(a: dict[str, Any]) -> str | None:
        apps = set(_typed_into(remote, a, extra()))
        return apps.pop() if len(apps) == 1 and "" not in apps else None

    return one


def _executes(remote: str) -> Callable[[dict[str, Any]], bool]:
    """Calls that run code (ADR-0027): scripts; starting a shell, an interpreter or a program
    by path; and typing or double-clicking into a program that runs what it is given."""
    if remote == "run_script":
        return lambda a: True
    if remote == "launch_app":

        def launches_code(a: dict[str, Any]) -> bool:
            name = str(a.get("name") or "")
            urls = [str(u) for u in a.get("urls") or []]
            by_path = any(c in name for c in "\\/:")
            return (
                by_path
                or code_hosts.is_interpreter(name)
                or any(not u.lower().startswith(("http://", "https://")) for u in urls)
            )

        return launches_code
    if remote in code_hosts.INPUT_TOOLS:
        return lambda a: _runs_code(remote, a, {})
    if remote == "run_steps":
        return lambda a: any(_runs_code(tool, t, a) for tool, t in _step_actions(a))
    return lambda a: False


def _reads(remote: str) -> Callable[[dict[str, Any]], list[str]]:
    """Local files a call reads (checked against secrets and protected folders)."""
    if remote == "clipboard_write":
        return lambda a: [str(a[k]) for k in ("image_path", "file_path") if a.get(k)]
    return lambda a: []


def _writes(remote: str) -> Callable[[dict[str, Any]], list[str]]:
    return lambda a: []


def _supersedes(remote: str) -> Callable[[dict[str, Any]], str | None]:
    """A newer read of the same window replaces older ones in the running task (ADR-0029)."""
    if remote == "get_window_state":
        return lambda a: f"window {a.get('pid')}:{a.get('window_id')}"
    return lambda a: None


def status() -> dict[str, Any]:
    """What the settings screen shows about computer use."""
    exe = find_driver()
    if exe is None:
        return {"installed": False}
    d = CuaDriver(exe)
    bundled = exe == bundled_driver()  # came with SPA (ADR-0039); paths, not strings
    try:
        return {
            "installed": True,
            "bundled": bundled,
            "path": str(exe),
            "version": d.version(),
            "telemetry": d.telemetry(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": True, "bundled": bundled, "path": str(exe), "error": str(exc)[:200]}


def prepare(
    remote: str, args: dict[str, Any], offer: Offer, driver_props: set[str], look: bool = False
) -> dict[str, Any]:
    """Arguments as SPA sends them: only offered ones, bounded trees, and a window screenshot
    only when the model asked for one and can see it (``look``, ADR-0030)."""
    allowed = set(_model_args(remote, offer, driver_props))
    args = {k: v for k, v in args.items() if k in allowed}
    if remote == "get_window_state":
        shot = look and args.get("include_screenshot") is True
        if shot and "max_image_dimension" in driver_props:
            args["max_image_dimension"] = MAX_IMAGE_SIDE
        args |= {
            "include_screenshot": shot,
            "include_accessibility_tree": True,
            "max_elements": min(int(args.get("max_elements") or MAX_ELEMENTS), MAX_ELEMENTS),
            "max_depth": MAX_DEPTH,
        }
    if remote == "get_desktop_state" and "max_image_dimension" in driver_props:
        side = _int(args.get("max_image_dimension")) or MAX_IMAGE_SIDE
        args["max_image_dimension"] = max(256, min(side, MAX_IMAGE_SIDE))
    if remote == "run_steps":
        # A copy: SPA fills in element tokens, and the model's own call stays as it was.
        args["steps"] = copy.deepcopy(args.get("steps") or [])
        for tool, target in _step_actions(args):
            if tool and tool not in STEP_TOOLS:
                raise ToolFailed(
                    f"run_steps cannot run {tool!r}; steps may only use "
                    + ", ".join(sorted(STEP_TOOLS))
                    + ". Call other tools directly."
                )
            for key in [k for k in target if k in HIDDEN_ARGS and k != "element_token"]:
                del target[key]
            if tool in ("get_window_state", "zoom"):
                target["include_screenshot"] = False
        observe = args.get("observe")
        if isinstance(observe, dict):
            args["observe"] = {k: v for k, v in observe.items() if k not in HIDDEN_ARGS}
            args["observe"]["include_screenshot"] = False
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
