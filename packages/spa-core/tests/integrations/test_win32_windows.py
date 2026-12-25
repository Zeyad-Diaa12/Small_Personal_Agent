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
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
CHILD, VISIBLE, PASSWORD, READ_ONLY = 0x4000_0000, 0x1000_0000, 0x20, 0x800
SELECT, CHARACTER = 0xB1, 0x102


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

    def field(self, window: int, text: str, style: int = 0, selected: tuple[int, int] = (0, 0)):
        hwnd = user32.CreateWindowExW(
            0, "EDIT", text, CHILD | VISIBLE | style, 0, 0, 80, 20, window, None, None, None
        )
        assert hwnd
        user32.SendMessageW(hwnd, SELECT, *selected)
        return int(hwnd)


def shown(window: int) -> list[str]:
    return [c.describe() for c in win32_ui.controls(window)]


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


def test_a_field_is_shown_with_what_it_holds_now(windows: Windows) -> None:
    """Windows itself keeps the text a field was made with, so SPA told the model the old one
    after typing (2026-12-25)."""
    main = windows.open("Save As")
    name = windows.field(main, "Untitled.txt", selected=(0, 8))
    windows.field(main, "a secret", PASSWORD)
    for letter in "R&D":
        user32.SendMessageW(name, CHARACTER, ord(letter), 0)
    assert shown(main) == ['Field "R&D.txt"', "Field (password, not shown)"]


def test_an_app_that_does_not_answer_is_asked_only_once(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = windows.open("Save As")
    for text in ("One", "Two", "Three"):
        windows.field(main, text)
    asked: list[int] = []
    monkeypatch.setattr(win32_ui, "_ask", lambda hwnd, *_: asked.append(hwnd))
    assert shown(main) == ['Field "One"', 'Field "Two"', 'Field "Three"']
    assert len(asked) == 1


def test_only_selected_text_that_typing_would_replace_is_dropped(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = windows.open("Save As")
    windows.field(main, "Untitled.txt", selected=(0, 8))
    assert win32_ui.drop_selected(main) and shown(main) == ['Field ".txt"']
    assert not win32_ui.drop_selected(main) and shown(main) == ['Field ".txt"']

    monkeypatch.setattr(win32_ui, "_children", lambda hwnd: pytest.fail("it looked"))
    assert not win32_ui.drop_selected(0)  # no window, not every window
    monkeypatch.undo()

    for style in (READ_ONLY, PASSWORD):
        fixed = windows.open("Fixed")
        held = windows.field(fixed, "Untitled.txt", style, selected=(0, -1))
        assert not win32_ui.drop_selected(fixed)
        assert user32.SendMessageW(held, 0xE, 0, 0) == len("Untitled.txt")


def test_with_several_fields_only_the_one_with_the_focus_counts(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = windows.open("Details")
    windows.field(main, "One", selected=(0, -1))
    second = windows.field(main, "Two", selected=(0, -1))
    monkeypatch.setattr(win32_ui, "_focus", lambda hwnd: None)
    assert not win32_ui.drop_selected(main)
    monkeypatch.setattr(win32_ui, "_focus", lambda hwnd: main)  # something else has it
    assert not win32_ui.drop_selected(main)
    monkeypatch.setattr(win32_ui, "_focus", lambda hwnd: second)
    assert win32_ui.drop_selected(main)
    assert shown(main) == ['Field "One"', "Field (has the focus)"]


def test_asking_who_has_the_keyboard_gives_an_answer_or_none() -> None:
    where, who = win32_ui.keyboard_in(), win32_uia.holder()
    assert where is None or all(isinstance(n, int) for n in where)
    assert who is None or isinstance(who.pid, int)


def test_a_window_whose_fields_get_no_keys_is_told_apart(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dialog opened, but its main window kept the keyboard (2026-12-25)."""
    main = windows.open("Notes")
    dialog, plain = windows.open("Save As", main), windows.open("Question", main)
    name = windows.field(dialog, "Untitled.txt", selected=(0, -1))
    for focus, elsewhere in ((main, True), (None, False), (dialog, False), (name, False)):
        monkeypatch.setattr(win32_ui, "_focus", lambda hwnd, focus=focus: focus)
        assert win32_ui.keyboard_elsewhere(dialog) is elsewhere
    monkeypatch.setattr(win32_ui, "_focus", lambda hwnd: main)
    assert not win32_ui.keyboard_elsewhere(plain)  # no field, so nothing to miss
    assert not win32_ui.keyboard_elsewhere(0)
    assert win32_ui.drop_selected(dialog) and shown(dialog) == ["Field"]  # its only field
