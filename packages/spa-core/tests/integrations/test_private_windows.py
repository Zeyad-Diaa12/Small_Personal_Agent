"""Computer use stays out of SPA's own windows (ADR-0073): settings, chats and approval cards are
the user's to press."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from spa_core.integrations import private_windows as pw
from spa_core.integrations import win32_ui
from spa_core.integrations.cua import diffing, predicates

COMPANION, CHILD, EDITOR, VAULT = 9, 10, 11, 12  # processes; CHILD draws inside SPA's window
SETTINGS, PART, NOTE, SAFE = 91, 92, 100, 120  # windows; PART is a piece of SETTINGS
EXES = {
    COMPANION: r"C:\Program Files\SPA\spa-companion.exe",
    CHILD: r"C:\WebView\msedgewebview2.exe",
    EDITOR: r"C:\Tools\editor.exe",
    VAULT: r"C:\Tools\KeePassXC.exe",
}
OWNERS = {
    SETTINGS: (COMPANION, "SPA Settings"),
    PART: (CHILD, ""),
    NOTE: (EDITOR, "Note"),
    SAFE: (VAULT, "Family safe"),
}


@pytest.fixture(autouse=True)
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pw, "process_exe", EXES.get)
    monkeypatch.setattr(pw, "window_owner_and_title", lambda w: OWNERS.get(w, (0, "")))
    monkeypatch.setattr(pw, "window_family", lambda w: {w, SETTINGS} if w == PART else {w})
    monkeypatch.setattr(pw, "visible_windows", lambda minimized=False: [SETTINGS, NOTE])


@pytest.mark.parametrize(
    "target",
    [
        {"pid": COMPANION, "window_id": SETTINGS},
        {"window_id": SETTINGS},
        {"pid": COMPANION},
        {"pid": EDITOR, "window_id": SETTINGS},  # a process that is not the window's
        {"pid": CHILD, "window_id": PART},
        {"app": "spa-companion"},
        {"app": "SPA"},
        {"window": "SPA"},
        {"steps": [{"click": {"app": "spa-companion.exe", "name": "Auto"}}]},
        {"steps": [{"tool": "click", "args": {"window_id": SETTINGS}}]},
        {"steps": [], "observe": {"window_id": SETTINGS}},
        {"steps": [{"wait_for": {"app": "SPA", "text": "Auto"}}]},
        {"steps": [{"click": {"window_id": NOTE}, "expect": [{"window_id": SETTINGS}]}]},
    ],
)
@pytest.mark.parametrize("tool", ["click", "type_text", "get_window_state", "press_key"])
def test_no_action_reaches_spas_own_window(tool: str, target: dict[str, Any]) -> None:
    reason = predicates.private_target(tool, target)
    assert reason is not None and "SPA's own window" in reason


def test_other_windows_are_not_affected() -> None:
    for target in ({"pid": EDITOR, "window_id": NOTE}, {"app": "Spa booking"}, {"label": "SPA"}):
        assert predicates.private_target("click", target) is None


def test_part_of_a_name_that_fits_a_window_spa_must_not_touch_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The driver takes part of a title or a program's name, and picks the window itself."""
    monkeypatch.setattr(pw, "visible_windows", lambda minimized=False: [SETTINGS, NOTE, SAFE])
    for name in ("settings", "companion", "family", "Pass"):
        for target in ({"window": name}, {"steps": [{"click": {"app": name}}]}):
            reason = predicates.private_target("run_steps", target)
            assert reason is not None and "window_id" in reason, name
    for name in ("Note", "editor", "Edit", ""):
        assert predicates.private_target("run_steps", {"window": name}) is None, name
    # A list leaves those windows out by itself, and a control's name is not a window's.
    assert predicates.private_target("list_windows", {"app": "settings"}) is None
    named = {"steps": [{"click": {"window_id": NOTE}, "expect": [{"name": "Sign in"}]}]}
    assert predicates.private_target("run_steps", named) is None
    named = {"steps": [{"click": {"window_id": NOTE, "name": "Settings"}}]}
    assert predicates.private_target("run_steps", named) is None


def test_a_process_alone_is_refused_when_one_of_its_windows_is_off_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Given only a process, the driver picks one of its windows."""
    monkeypatch.setitem(OWNERS, 101, (EDITOR, "New tab - InPrivate"))
    windows = [SETTINGS, NOTE, 101, PART]
    monkeypatch.setattr(pw, "visible_windows", lambda minimized=False: windows)
    for pid in (EDITOR, CHILD):
        reason = predicates.private_target("press_key", {"pid": pid})
        assert reason is not None and "window_id" in reason
    # A number that is no window, or another program's, does not say which one is meant.
    for window in (0, 555, SAFE):
        target = {"pid": EDITOR, "window_id": window}
        assert predicates.private_target("press_key", target) is not None, window
    assert predicates.private_target("press_key", {"pid": EDITOR, "window_id": NOTE}) is None
    # Closing a program is not working in its windows, and SPA's own stays refused.
    assert predicates.private_target("kill_app", {"pid": EDITOR}) is None
    assert predicates.private_target("kill_app", {"pid": COMPANION}) is not None


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_a_popup_belongs_to_the_window_that_opened_it(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    assert sys.platform == "win32"  # the type checker runs on Linux too (CI)
    monkeypatch.undo()  # the real windows, never shown
    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [
        ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
        *[ctypes.c_int] * 4, *[ctypes.c_void_p] * 4,
    ]  # fmt: skip
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    popup, child = 0x80000000, 0x40000000

    def window(style: int, above: int | None) -> int:
        made = user32.CreateWindowExW(0, "Static", "", style, 0, 0, 9, 9, above, None, None, None)
        assert made
        return made

    owner = window(popup, None)
    try:
        opened = window(popup, owner)
        assert owner in pw.window_family(opened)
        assert pw.window_family(window(child, opened)) >= {owner, opened}
    finally:
        user32.DestroyWindow(owner)


def test_the_character_on_screen_does_not_stop_a_picture_of_the_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert predicates.private_target("get_desktop_state", {}) is None
    monkeypatch.setattr(pw, "visible_windows", lambda minimized=False: [SETTINGS, SAFE])
    assert predicates.private_target("get_desktop_state", {}) is not None


def test_a_dialog_of_spas_own_is_not_handed_to_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win32_ui, "windows_of", lambda pid: [(SETTINGS, "SPA")])
    said = diffing.describe_waiting_window({"pid": COMPANION, "window_id": 90}, lambda key: None)
    assert "Tell the user" in said and str(SETTINGS) not in said
