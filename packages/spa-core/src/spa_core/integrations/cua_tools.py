# ruff: noqa: E501 - a table of one-line descriptions reads better unwrapped.
"""What SPA offers of each cua-driver tool (ADR-0026, ADR-0029): risk, a short description,
the arguments the model may set, a group for the catalog, and whether it is sent every step.

cua-driver 0.71 has about 60 tools whose own descriptions and schemas add up to some 35k tokens,
more than a small model's whole context. So the model gets short descriptions written here, only
the arguments that matter, and only the ``core`` tools on every step. It loads the rest by name
with ``find_tools`` when a task needs them. Tools added by a later driver version are offered
the same way: deferred, risk unknown, first sentence of the driver's own description.
"""

from __future__ import annotations

from dataclasses import dataclass

# Arguments never shown to the model: sessions, revisions and captures are SPA's or the
# driver's business, screenshots are never saved to disk, and element tokens are built by SPA
# from the control number the model gives.
HIDDEN_ARGS = frozenset(
    {
        "session", "ui_tree_revision", "capture_id", "from_zoom", "element_token", "target",
        "screenshot_out_file", "full_output", "verbose", "tree_format", "capture_mode",
        "max_dimension", "include_screenshot", "display_only", "include_accessibility_tree",
        "since", "delivery_mode", "input_route", "continuation", "snapshot_format", "scope",
    }
)  # fmt: skip
# Tools that act on a control take ``element_index`` from the model; SPA turns it into the
# driver's ``element_token`` (or adds ``snapshot_id`` on drivers before 0.71).
ELEMENT_TOOLS = frozenset(
    {
        "click",
        "double_click",
        "right_click",
        "type_text",
        "set_value",
        "press_key",
        "hotkey",
        "scroll",
    }
)

W = ("pid", "window_id")


@dataclass(frozen=True)
class Offer:
    risk: str
    description: str
    group: str
    args: tuple[str, ...] | None = None  # None: every argument the driver has, minus HIDDEN_ARGS
    core: bool = False
    watches: bool = False  # only looks, so the same result again is not a loop yet (ADR-0053)


OFFERS: dict[str, Offer] = {
    # ---- windows and apps ----------------------------------------------------------------------
    "list_apps": Offer("read_only", "List running apps with their pid.", "windows", ()),
    "list_windows": Offer(
        "read_only",
        "List open windows: pid, window_id and title, and the tabs of each browser "
        "window. Start here to find a window or an open page.",
        "windows", ("pid", "app", "on_screen_only"), core=True, watches=True,
    ),
    "get_window_state": Offer(
        "read_only",
        "Read a window: its fields and what they hold, its buttons, and any open dialog. Long "
        "lists are shortened; pass query to find controls by name or open such a list.",
        "windows", (*W, "query", "include_screenshot"), core=True, watches=True,
    ),
    "run_steps": Offer(
        "sensitive",
        "Do several actions in one call: steps like {\"click\": {\"element_index\": 5}} "
        "or {\"type_text\": {...}}; add observe:{} to see "
        "what changed.",
        # Not sent every step: a 4B model looped on its step format, while single actions
        # report what they did (ADR-0035 note). Loaded through find_tools.
        "keyboard and mouse", ("steps", "app", "window", "pid", "window_id", "observe", "delay_ms"),
    ),
    "bring_to_front": Offer("sensitive", "Bring a window to the front.", "windows", W),
    "launch_app": Offer(
        "sensitive", "Start an app in the background by name (or open URLs in it).", "windows",
        ("name", "urls", "start_minimized"),
    ),
    "kill_app": Offer("destructive", "Force-quit an app; unsaved work is lost.", "windows", ("pid",)),
    "set_window_frame": Offer(
        "sensitive", "Move or resize a window.", "windows", (*W, "x", "y", "width", "height")
    ),
    "invoke_menu": Offer(
        "sensitive", "Choose a menu item by its path, e.g. [\"File\", \"Save As\"].", "windows", (*W, "path")
    ),
    "verify_state": Offer(
        "read_only", "Check that a window shows what you expect (waits briefly).", "windows",
        (*W, "expect", "timeout_ms"), watches=True,
    ),
    "debug_window_info": Offer("read_only", "Diagnostics about an app's windows.", "windows", ("pid",)),
    # ---- keyboard and mouse ---------------------------------------------------------------------
    "click": Offer(
        "sensitive", "Click a control by its label or number. count 2 double-clicks; button right opens its menu.",
        "keyboard and mouse", (*W, "label", "element_index", "x", "y", "button", "count", "modifier"), core=True,
    ),
    "double_click": Offer(
        "sensitive", "Double-click a control, or a point (x, y) of the window's screenshot.",
        "keyboard and mouse", (*W, "label", "element_index", "x", "y"),
    ),
    "right_click": Offer(
        "sensitive", "Right-click a control, or a point (x, y) of the window's screenshot.",
        "keyboard and mouse", (*W, "label", "element_index", "x", "y"),
    ),
    "type_text": Offer(
        "sensitive", "Type where the cursor is, such as a cell or a canvas. For a field use fill.", "keyboard and mouse",
        (*W, "label", "element_index", "text"), core=True,
    ),
    # Offered as ``fill`` (ADR-0069): the driver's own set_value reports success in web-based apps
    # that never heard of the text.
    "set_value": Offer(
        "sensitive",
        "Put text into one or more fields of a window, by the names the window shows, and check "
        "each one. The way to fill in a form: give every field in one call. It never presses a "
        "button, Enter or Tab.",
        "keyboard and mouse", (*W, "fields", "existing"), core=True,
    ),
    "press_key": Offer(
        "sensitive", "Press one key, e.g. return or tab, optionally with modifiers.",
        "keyboard and mouse", (*W, "label", "element_index", "key", "modifiers"), core=True,
    ),
    "hotkey": Offer(
        "sensitive", "Press a key combination, e.g. [\"ctrl\", \"s\"].", "keyboard and mouse",
        (*W, "keys"),
    ),
    "scroll": Offer(
        "sensitive", "Scroll a window or a control.", "keyboard and mouse",
        (*W, "label", "element_index", "direction", "amount", "by"), core=True,
    ),
    "drag": Offer(
        "sensitive", "Drag from one point of the window's screenshot to another.",
        "keyboard and mouse", (*W, "from_x", "from_y", "to_x", "to_y", "button"),
    ),
    "move_cursor": Offer("reversible", "Move SPA's on-screen cursor marker (not the real mouse).", "cursor and sessions"),
    # ---- screen and vision -------------------------------------------------------------------------
    "get_desktop_state": Offer(
        "read_only", "See what is on the screen now: a picture of each connected display, the main one "
        "first, and the windows on it. Use it when the user asks what is on their screen or on "
        "another display.",
        # Every step: asked what was on the screen, a model listed window titles instead
        # (2026-12-05). Without vision it says so first (displays.in_words).
        "screen", ("display", "max_image_dimension"), core=True, watches=True,
    ),
    "zoom": Offer(
        "read_only", "Zoom into part of a window's screenshot (needs a model that can see images).",
        "screen", (*W, "x1", "y1", "x2", "y2"),
    ),
    "get_screen_size": Offer("read_only", "The size of each display, and the main one's scale.", "screen", ()),
    "get_cursor_position": Offer("read_only", "Where the mouse pointer is.", "screen", ()),
    "parse_visual_regions": Offer(
        "read_only", "Find text and icon regions in a screenshot capture.", "screen", ("capture_id", "options")
    ),
    # ---- clipboard -----------------------------------------------------------------------------------
    "clipboard_read": Offer("sensitive", "Read the clipboard (include_text for its text).", "clipboard", ("include_text",)),
    "clipboard_write": Offer(
        "reversible", "Put text, an image file or a file on the clipboard.", "clipboard",
        ("text", "image_path", "file_path"),
    ),
    # ---- automation -----------------------------------------------------------------------------------
    "run_script": Offer(
        "destructive", "Run a JavaScript program that drives apps (always asks).", "automation",
        ("script", "max_calls", "timeout_ms"),
    ),
    # ---- cursor and sessions ------------------------------------------------------------------------
    "start_session": Offer("reversible", "Start a driver session (optional).", "cursor and sessions", ("capture_scope",)),
    "end_session": Offer("reversible", "End the driver session.", "cursor and sessions", ()),
    "get_session": Offer("read_only", "The driver session's status.", "cursor and sessions", ()),
    "list_sessions": Offer("read_only", "List driver sessions.", "cursor and sessions", ("limit",)),
    "get_agent_cursor_state": Offer("read_only", "The on-screen cursor marker's settings.", "cursor and sessions", ()),
    "set_agent_cursor_enabled": Offer("reversible", "Show or hide the on-screen cursor marker.", "cursor and sessions", ("enabled",)),
    "set_agent_cursor_badge": Offer("reversible", "Show or hide the cursor marker's label.", "cursor and sessions", ("show_session_label",)),
    "set_agent_cursor_motion": Offer("reversible", "How the cursor marker moves.", "cursor and sessions", ("style", "timing")),
    "set_agent_cursor_theme": Offer("reversible", "The cursor marker's theme.", "cursor and sessions", ("theme_id", "reduced_motion")),
    # ---- the driver itself -----------------------------------------------------------------------------
    "get_guide": Offer("read_only", "Read cua-driver's own guide on a topic, e.g. batching.", "driver", ("topic",)),
    "get_config": Offer("read_only", "The driver's settings.", "driver", ()),
    "get_recording_state": Offer("read_only", "Whether the driver is recording (SPA never records).", "driver", ()),
    "health_report": Offer("read_only", "Driver diagnostics.", "driver", ("include", "skip")),
    "check_permissions": Offer("read_only", "Check the driver's Windows permissions.", "driver", ()),
    "get_accessibility_tree": Offer("read_only", "Old: processes and windows (use list_windows).", "driver", ()),
    "escalate_session": Offer("reversible", "Old session tool (use start_session).", "cursor and sessions", ()),
    "get_session_state": Offer("read_only", "Old session tool (use get_session).", "cursor and sessions", ()),
}  # fmt: skip

SPA_BROWSER = "web pages go through SPA's browser, which keeps the user's sign-ins apart"

# Never offered, with the reason Settings shows (ADR-0029).
HELD_BACK: dict[str, str] = {
    "set_config": "could turn telemetry or update checks back on",
    "check_for_update": "reaches the internet; SPA never updates the driver",
    "install_ffmpeg": "downloads and installs a program",
    "install_extension": "downloads and installs a driver extension",
    "start_recording": "records the screen to disk; SPA never stores screenshots",
    "stop_recording": "belongs to recording, which SPA never starts",
    "replay_trajectory": "replays recorded actions without asking for each one",
    # Web pages go through SPA's own browser instead (ADR-0040 §5).
    "browser_prepare": SPA_BROWSER,
    "get_browser_state": SPA_BROWSER,
    "page": SPA_BROWSER,
    "browser_navigate": SPA_BROWSER,
    "browser_click": SPA_BROWSER,
    "browser_type": SPA_BROWSER,
    "browser_select": SPA_BROWSER,
    "browser_pointer": SPA_BROWSER,
    "browser_dialog": SPA_BROWSER,
    "browser_motion_policy": SPA_BROWSER,
    "browser_download": SPA_BROWSER,
    "browser_set_input_files": SPA_BROWSER,
}

GROUP_ORDER = (
    "windows", "keyboard and mouse", "screen", "clipboard", "automation",
    "cursor and sessions", "driver", "other",
)  # fmt: skip
