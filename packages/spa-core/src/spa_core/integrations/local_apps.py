"""Apps that keep what is typed into them on this computer (ADR-0027 note, 2026-12-02).

Once a chat has read text written by others, anything that sends data off the computer asks.
With computer use, typing is such a route: into a browser, a mail or chat app, anything that
can send what it is given. So keyboard input aimed at an app counts as sending, unless the app
is local: built in here, or added by the user in Settings > Computer use.

The app is what Windows says owns the ``pid`` the driver types into (and the ``window_id``,
when both are given). A name the model wrote never counts: the driver may not even receive it.
An app SPA cannot identify for sure counts as one that sends, and asks every time. Office
apps count as local: a document that syncs goes to the user's own storage, not to whoever wrote
the text (the ADR note lists what this leaves open).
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


def target_app(
    t: dict[str, Any], outer: dict[str, Any], extra: list[str] | None = None
) -> str | None:
    """The app keyboard input goes to, as Windows reports it, or None when SPA can't be sure.

    cua-driver types into the window ``window_id``, also while another window of the program
    has the focus (0.71.1, tried 2026-12-22); it must belong to the same program as ``pid``. A
    Store app's window belongs to a host process and is known only by its title, which counts
    only when it names a local app exactly. None when: no id is given, an id can't be looked up,
    the two disagree, the step aims elsewhere (``scope`` other than the window, or an element
    token the model wrote), or only a name says which app."""
    if t.get("element_token") is not None or t.get("scope", outer.get("scope")) not in (
        None,
        "window",
    ):
        return None
    raw_pid, raw_window = t.get("pid", outer.get("pid")), t.get("window_id", outer.get("window_id"))
    pid, window = _int(raw_pid), _int(raw_window)
    if (raw_pid is not None and pid is None) or (raw_window is not None and window is None):
        return None
    by_pid = by_window = None
    if pid is not None:
        exe = private_windows.process_exe(pid)
        if not exe:
            return None
        by_pid = app_key(exe)
    if window is not None:
        owner, title = private_windows.window_owner_and_title(window)
        exe = private_windows.process_exe(owner) if owner else None
        if not exe:
            return None
        by_window = app_key(exe)
        if by_window == STORE_HOST:
            name = title.strip().lower()
            store_app = name if name in LOCAL_APPS or name in (extra or []) else None
            # The app's own process, when the model gave it, is where the keys go.
            if by_pid is not None and by_pid != STORE_HOST:
                return by_pid
            return store_app
    if by_pid is not None and by_window is not None and by_pid != by_window:
        return None
    app = by_window or by_pid
    return None if app == STORE_HOST else app


def typing_targets(
    actions: list[tuple[str, dict[str, Any]]], outer: dict[str, Any], extra: list[str] | None = None
) -> list[str]:
    """The apps the keyboard actions go to, in order; "" for one SPA cannot identify."""
    return [
        target_app(t, outer, extra) or ""
        for tool, t in actions
        if any(part in TYPING_TOOLS for part in tool.split("+"))
    ]


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
