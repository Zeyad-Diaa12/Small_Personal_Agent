"""The window manager's answers about windows this test makes itself: outside the screen, never
in front and gone at the end. Windows only (ADR-0076)."""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest

if sys.platform != "win32":
    pytest.skip("asks the Windows window manager", allow_module_level=True)

import ctypes
import os
from ctypes import wintypes

from spa_core.integrations import win32_ui, win32_uia

POPUP, CAPTION = 0x8000_0000, 0x00C0_0000
TOOL_WINDOW, SHOW_WITHOUT_FOCUS = 0x80, 8
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HANDLE, wintypes.HANDLE, wintypes.LPVOID,
]  # fmt: skip
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
user32.DestroyWindow.argtypes = [wintypes.HWND]


class Windows:
    def __init__(self) -> None:
        self.made: list[int] = []

    def open(self, title: str, owner: int | None = None, cls: str = "STATIC", w: int = 90) -> int:
        style = POPUP | (CAPTION if cls == "STATIC" else 0)
        hwnd = user32.CreateWindowExW(
            TOOL_WINDOW, cls, title, style, -9000, -9000, w, 60, owner, None, None, None
        )
        assert hwnd
        user32.ShowWindow(hwnd, SHOW_WITHOUT_FOCUS)
        self.made.append(int(hwnd))
        return int(hwnd)


@pytest.fixture
def windows() -> Iterator[Windows]:
    opened = Windows()
    yield opened
    for hwnd in reversed(opened.made):
        user32.DestroyWindow(hwnd)


def test_an_owned_window_is_found_through_its_owners(windows: Windows) -> None:
    main = windows.open("Notes")
    windows.open("Unrelated")
    assert win32_ui.opened_over(main) == []
    dialog = windows.open("Save As", main)
    windows.open("Saves the note", main, cls="tooltips_class32")
    assert [(p.hwnd, p.title, p.pid) for p in win32_ui.opened_over(main)] == [
        (dialog, "Save As", os.getpid())
    ]
    inner = windows.open("Replace it?", dialog)
    assert {p.hwnd for p in win32_ui.opened_over(main)} == {dialog, inner}
    assert [p.hwnd for p in win32_ui.opened_over(dialog)] == [inner]
    more = windows.open("Which one?", dialog)  # Windows itself names only one of the two
    assert {p.hwnd for p in win32_ui.opened_over(main)} == {dialog, inner, more}


def test_the_dialog_that_blocks_a_window_is_the_one_that_waits(windows: Windows) -> None:
    main = windows.open("Notes")
    dialog = windows.open("Save As", main)
    assert win32_ui.waiting_over(main) is None and not win32_ui.is_disabled(main)
    user32.EnableWindow(main, False)
    assert win32_ui.is_disabled(main) and win32_ui.waiting_over(main) == (dialog, "Save As")
    assert win32_ui.opened_over(dialog) == []  # never the window behind it


def test_another_store_app_is_not_what_waits(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One process of Windows frames every Store app, so its other windows are other apps."""
    main, _ = windows.open("Sums"), windows.open("Weather")
    user32.EnableWindow(main, False)
    assert win32_ui.waiting_over(main) is not None  # a program of its own: any window counts
    monkeypatch.setattr(win32_ui, "class_of", lambda hwnd: win32_ui.STORE_FRAME)
    assert win32_ui.waiting_over(main) is None


def test_what_a_window_says_about_itself(windows: Windows) -> None:
    main = windows.open("Notes")
    assert win32_ui.exists(main) and win32_ui.title_of(main) == "Notes"
    assert win32_ui.class_of(main) == "STATIC" and win32_ui.store_content(main) == set()
    assert win32_ui.in_front() != main and not win32_ui.in_menu(main)
    user32.DestroyWindow(windows.made.pop())
    assert not win32_ui.exists(main) and win32_ui.opened_over(main) == []


def test_asking_who_has_the_keyboard_gives_an_answer_or_none() -> None:
    where, who = win32_ui.keyboard_in(), win32_uia.holder()
    assert where is None or all(isinstance(n, int) for n in where)
    assert who is None or isinstance(who.pid, int)
