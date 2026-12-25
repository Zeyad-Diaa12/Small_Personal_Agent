"""Constants and exceptions for SPA's cua-driver integration (ADR-0026, ADR-0035, ADR-0038)."""

from __future__ import annotations

from spa_core.integrations.cua_tools import ELEMENT_TOOLS

SERVER = "computer"
MAX_RESULT_CHARS = 6_000
MAX_WINDOW_READ_CHARS = 32_000
# Web-based apps nest their forms about 30 levels deep: at 16 a whole form was missing from the
# read, and only ``elements_complete`` said so (ADR-0069).
MAX_ELEMENTS, MAX_DEPTH = 1_000, 60
# Waits before another read of a web-based window that shows only its frame: such an app builds
# what it shows to readers only after the first one asks.
SHELL_WAITS = (0.3, 0.5, 0.8, 1.2)
WEB_HOSTS = ("CHROME_RENDERWIDGETHOSTHWND", "CHROME_WIDGETWIN_1", "INTERNET EXPLORER_SERVER")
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
# Tools that act inside one app's window: one answer can cover the app for a task (ADR-0066).
APP_TOOLS = frozenset({
    "click", "double_click", "right_click", "type_text", "set_value", "press_key", "hotkey",
    "scroll", "drag", "invoke_menu",
})  # fmt: skip
# Tools that press at a place: a real click needs a verified, uncovered position (ADR-0067).
POINTER_TOOLS = frozenset({"click", "double_click", "right_click", "drag"})
# What SPA's own pointer shows for each action on a control (ADR-0071).
POINTED = {
    "click": "click", "double_click": "click", "right_click": "click", "drag": "click",
    "type_text": "type", "set_value": "type", "scroll": "scroll",
}  # fmt: skip
# Reads of where controls are get their own driver session, so the model's numbers stay valid.
POINTER_SESSION = "spa-pointer"
WINDOW_TOOLS = ELEMENT_TOOLS | {"get_window_state", "invoke_menu", "drag", "zoom"}
REPORTED = (ELEMENT_TOOLS | {"invoke_menu", "drag"}) - {"get_window_state"}
VERBS = {
    "click": "Clicked",
    "double_click": "Double-clicked",
    "right_click": "Right-clicked",
    "type_text": "Typed into",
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
FRONT = " (with a real click, the window in front for a moment)"
IN_FRONT = " (sent with the window in front for a moment)"
# The driver cannot reach this kind of window from behind; it says so in either way.
NO_ROUTE = ("no background route", "background delivery is not available")
SCROLLED = (
    "The window scrolled; it has the same controls as before. All of them work by name, also the "
    "ones out of sight."
)
ERASERS = ("backspace", "delete", "del")
MAX_ERASED = 3  # letters in a row; a model that went on ate the whole note (2026-12-12)
WHOLE_TEXT = (
    "To change what a field holds, call computer__fill with the field's whole new text and "
    'existing: "replace".'
)
NOT_VERIFIED = "not verified"  # the driver sent the text but could not read it back
LOOKED = (
    "\n\nSPA took the screenshot below to show the window as it is now. Look at it before the "
    "next step; click, double_click and right_click also take a point x, y of it."
)
READ_ON = "Read the window to see what changed."
UNREAD = "SPA could not read the window after this action; read it to check."
NONE_FOUND = "Found 0 window(s)"

FILL = "fill"  # what SPA offers in place of the driver's set_value
FILL_SCHEMA = {
    "fields": {
        "type": "object",
        "description": (
            "Each field's name as the window shows it, and its text. A box for people or tags "
            'takes several separated by ";". A tick box takes "yes" or "no".'
        ),
        "additionalProperties": {"type": "string"},
    },
    "existing": {
        "type": "string",
        "enum": ["add", "replace"],
        "description": "For a large field that already holds text: add above it, or replace it.",
    },
}
ARG_DOCS = {
    "pid": "Process id, from list_windows. Leave out to use the window you read last.",
    "window_id": "Window id, from list_windows. Leave out to use the window you read last.",
    "element_index": "Control number [N], from get_window_state.",
    "label": "Exact name shown in the window. A digit key also accepts its digit as a string.",
    "x": "Pixels from the left of the window's screenshot (only after you looked at it).",
    "y": "Pixels from the top of the window's screenshot (only after you looked at it).",
    "path": "Menu item names from the top menu down.",
    "display": "Only this display: 1 is the main one. Leave it out to see all of them.",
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
