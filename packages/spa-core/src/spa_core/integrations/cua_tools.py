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
        "since", "delivery_mode", "input_route", "continuation", "snapshot_format",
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


OFFERS: dict[str, Offer] = {
    # ---- windows and apps ----------------------------------------------------------------------
    "list_apps": Offer("read_only", "List running and installed apps with their pid.", "windows", (), core=True),
    "list_windows": Offer(
        "read_only", "List open windows: pid, window_id and title. Start here to find a window.",
        "windows", ("pid", "app", "on_screen_only"), core=True,
    ),
    "get_window_state": Offer(
        "read_only",
        "Read a window's controls as a numbered tree. Use a number as element_index in click, "
        "type_text and the other actions. Read again after the window changes.",
        "windows", (*W, "query", "max_elements", "include_screenshot"), core=True,
    ),
    "run_steps": Offer(
        "sensitive",
        "Do several actions in one call: steps like {\"click\": {\"app\": \"Calculator\", "
        "\"role\": \"button\", \"name\": \"7\"}} or {\"type_text\": {...}}; add observe:{} to see "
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
        (*W, "expect", "timeout_ms"),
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
        "sensitive", "Type text into a control.", "keyboard and mouse",
        (*W, "label", "element_index", "text"), core=True,
    ),
    "set_value": Offer(
        "sensitive", "Set a text field's whole value.", "keyboard and mouse",
        (*W, "label", "element_index", "value"), core=True,
    ),
    "press_key": Offer(
        "sensitive", "Press one key, e.g. return or tab, optionally with modifiers.",
        "keyboard and mouse", (*W, "label", "element_index", "key", "modifiers"), core=True,
    ),
    "hotkey": Offer(
        "sensitive", "Press a key combination, e.g. [\"ctrl\", \"s\"].", "keyboard and mouse",
        (*W, "keys"), core=True,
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
        "read_only", "Take a screenshot of the whole screen (needs a model that can see images).",
        "screen", ("max_image_dimension",),
    ),
    "zoom": Offer(
        "read_only", "Zoom into part of a window's screenshot (needs a model that can see images).",
        "screen", (*W, "x1", "y1", "x2", "y2"),
    ),
    "get_screen_size": Offer("read_only", "The screen's size and scale.", "screen", ()),
    "get_cursor_position": Offer("read_only", "Where the mouse pointer is.", "screen", ()),
    "parse_visual_regions": Offer(
        "read_only", "Find text and icon regions in a screenshot capture.", "screen", ("capture_id", "options")
    ),
    # ---- browser ------------------------------------------------------------------------------------
    "browser_prepare": Offer(
        "sensitive", "Attach the browser tools to an open browser window (pid, window_id).",
        "browser", ("pid", "window_id", "allow_launch"),
    ),
    "get_browser_state": Offer(
        "read_only", "Read a browser tab's page as a list of elements with refs.", "browser",
        ("pid", "window_id", "tab_id", "target_id", "query", "scope_ref"),
    ),
    "page": Offer(
        "read_only", "Read a page's text, or query its DOM with a CSS selector.", "browser",
        ("pid", "window_id", "action", "css_selector", "attributes"),
    ),
    "browser_navigate": Offer("sensitive", "Open a URL in a prepared browser tab.", "browser"),
    "browser_click": Offer("sensitive", "Click a page element by its ref.", "browser"),
    "browser_type": Offer("sensitive", "Type into a page element by its ref.", "browser"),
    "browser_select": Offer("sensitive", "Pick an option of a <select> element.", "browser"),
    "browser_pointer": Offer("sensitive", "Hover, right-click, double-click, scroll or drag on a page.", "browser"),
    "browser_dialog": Offer("sensitive", "Read, accept or dismiss a page's alert or confirm dialog.", "browser"),
    "browser_motion_policy": Offer("reversible", "Turn reduced motion on or off for a tab.", "browser"),
    "browser_download": Offer(
        "sensitive", "Download a linked file into a folder (destination_root).", "browser"
    ),
    "browser_set_input_files": Offer(
        "destructive", "Attach local files to a page's upload field (they are sent to the site).",
        "browser",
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

# Never offered, with the reason Settings shows (ADR-0029).
HELD_BACK: dict[str, str] = {
    "set_config": "could turn telemetry or update checks back on",
    "check_for_update": "reaches the internet; SPA never updates the driver",
    "install_ffmpeg": "downloads and installs a program",
    "install_extension": "downloads and installs a driver extension",
    "start_recording": "records the screen to disk; SPA never stores screenshots",
    "stop_recording": "belongs to recording, which SPA never starts",
    "replay_trajectory": "replays recorded actions without asking for each one",
}

GROUP_ORDER = (
    "windows", "keyboard and mouse", "browser", "screen", "clipboard", "automation",
    "cursor and sessions", "driver", "other",
)  # fmt: skip
