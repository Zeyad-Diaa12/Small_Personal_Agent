"""Constants and exceptions for SPA's cua-driver integration (ADR-0026, ADR-0035, ADR-0038)."""

from __future__ import annotations

from spa_core.integrations.cua_tools import ELEMENT_TOOLS

SERVER = "computer"
MAX_RESULT_CHARS = 6_000
MAX_WINDOW_READ_CHARS = 32_000
MAX_VALUE_CHARS = 80
MAX_ELEMENTS, MAX_DEPTH = 400, 16
# Environment for every cua-driver process: no telemetry, no update check (checked 0.28, 0.71).
PRIVATE_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "0"}

STEP_TOOLS = frozenset(
    {
        "click",
        "double_click",
        "right_click",
        "set_value",
        "type_text",
        "press_key",
        "hotkey",
        "scroll",
        "drag",
        "move_cursor",
        "get_window_state",
        "zoom",
    }
)
STEP_KEYS = frozenset({"tool", "args", "wait_for", "expect", "timeout_ms"})
MAX_IMAGE_SIDE = 1280
WINDOW_TOOLS = ELEMENT_TOOLS | {"get_window_state", "invoke_menu", "drag", "zoom"}
REPORTED = (ELEMENT_TOOLS | {"invoke_menu", "drag"}) - {"get_window_state"}
VERBS = {
    "click": "Clicked",
    "double_click": "Double-clicked",
    "right_click": "Right-clicked",
    "type_text": "Typed into",
    "set_value": "Set the value of",
    "press_key": "Pressed a key in",
    "hotkey": "Pressed keys in",
    "scroll": "Scrolled",
    "invoke_menu": "Chose a menu item in",
    "drag": "Dragged in",
}
COORDS = ("x", "y", "from_x", "from_y", "to_x", "to_y")
CALL_SECONDS = 20.0
SPACE = " (pressed with Space)"
CLASSIC = {"TabItem": ("SYSTABCONTROL32",), "ListItem": ("LISTBOX",)}
KEYS = ("type_text", "press_key", "hotkey")
RENUMBERED = "\nControls were renumbered; use labels, or read the window for numbers."
FRONT = " (with a real click, the window in front for a moment)"
IN_FRONT = " (sent with the window in front for a moment)"
NO_ROUTE = "no background route"
NONE_FOUND = "Found 0 window(s)"

ARG_DOCS = {
    "pid": "Process id, from list_windows. Leave out to use the window you read last.",
    "window_id": "Window id, from list_windows. Leave out to use the window you read last.",
    "element_index": "Control number [N], from get_window_state.",
    "label": "The control's name as the window read shows it, e.g. Seven or Save.",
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
