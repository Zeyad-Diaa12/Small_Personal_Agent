"""Apps that keep what is typed into them on this computer (ADR-0027 note, 2026-12-02).

Once a chat has read text written by others, anything that sends data off the computer asks.
With computer use, typing is such a route: into a browser, a mail or chat app, anything that
can send what it is given. So keyboard input aimed at an app counts as sending, unless the app
is local: built in here, or added by the user in Settings > Computer use. The app is found
from the target window, asked of Windows itself, or from the name the model gave.

An app SPA cannot identify counts as one that sends. Office apps count as local: a document
that syncs goes to the user's own storage, not to whoever wrote the text.
"""

from __future__ import annotations

from typing import Any

from spa_core.config.settings import app_key
from spa_core.integrations import private_windows

# Executable stems, and the names people know them by.
LOCAL_APPS = frozenset(
    {
        "calculator", "calculatorapp", "calc", "notepad", "mspaint", "paint", "wordpad",
        "write", "charmap", "snippingtool", "winword", "word", "excel", "powerpnt",
        "powerpoint", "onenote", "visio", "winproj",
    }
)  # fmt: skip
# Windows of Store apps belong to this host process; their title names the app.
STORE_HOST = "applicationframehost"
# Keyboard input. Pressing Enter or pasting is enough to send in many apps.
TYPING_TOOLS = frozenset({"type_text", "set_value", "press_key", "hotkey"})


def is_local(app: str, extra: list[str]) -> bool:
    key = app_key(app)
    return bool(key) and (key in LOCAL_APPS or key in extra)


def target_app(t: dict[str, Any], outer: dict[str, Any]) -> str | None:
    """The app keyboard input goes to: from the window's process (Windows' own answer), else
    from the name the model gave. None when nothing says."""
    pid = _int(t.get("pid", outer.get("pid")))
    window = _int(t.get("window_id", outer.get("window_id")))
    if window:
        owner, title = private_windows.window_owner_and_title(window)
        exe = private_windows.process_exe(owner) if owner else None
        if exe and app_key(exe) != STORE_HOST:
            return app_key(exe)
        if exe and title.strip():
            return app_key(title)
    if pid:
        exe = private_windows.process_exe(pid)
        if exe and app_key(exe) != STORE_HOST:
            return app_key(exe)
    for name in (t.get("app"), outer.get("app"), t.get("window"), outer.get("window")):
        if isinstance(name, str) and name.strip():
            return app_key(name)
    return None


def typing_targets(actions: list[tuple[str, dict[str, Any]]], outer: dict[str, Any]) -> list[str]:
    """The apps the keyboard actions go to, in order; "" for one SPA cannot identify."""
    return [
        target_app(t, outer) or ""
        for tool, t in actions
        if any(part in TYPING_TOOLS for part in tool.split("+"))
    ]


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
