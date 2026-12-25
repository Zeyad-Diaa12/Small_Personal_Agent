"""A window manager that exists only in the tests (ADR-0076): which windows are open, who owns
them, which one is in front and what has the keyboard. No real window is asked or touched."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from spa_core.integrations import private_windows, win32_ui, win32_uia
from spa_core.integrations.win32_ui import Control, Look, Popup


@dataclass
class Win:
    title: str
    pid: int = 1
    owner: int = 0
    cls: str = "AppWindow"
    enabled: bool = True
    style: int = 0x00C00000  # with a title bar
    ex_style: int = 0
    controls: list[Control] = field(default_factory=list)
    content: set[int] = field(default_factory=set)  # the processes of a Store app's content


class Desktop:
    """``windows`` in order, front first."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.windows: dict[int, Win] = {}
        self.exes = {1: r"C:\apps\sums.exe", 9: r"C:\apps\other.exe"}
        self.front = 0
        self.keyboard: tuple[int, int] | None = None
        self.holder: win32_uia.Holder | None = win32_uia.Holder(1, "Window", "Sums")
        self.menu = False
        self.dropped: list[int] = []  # windows whose selected text was deleted before typing
        self.elsewhere = False  # another window of the program has the keyboard
        patches = {
            "opened_over": self.opened_over,
            "waiting_over": self.waiting_over,
            "windows_of": lambda pid: [
                (h, w.title) for h, w in self.windows.items() if w.pid == pid
            ],
            "is_disabled": lambda h: h in self.windows and not self.windows[h].enabled,
            "exists": lambda h: h in self.windows,
            "title_of": lambda h: self.windows[h].title if h in self.windows else "",
            "class_of": lambda h: self.windows[h].cls.upper() if h in self.windows else "",
            "owner_of": lambda h: self.windows[h].pid if h in self.windows else None,
            "in_front": lambda: self.front,
            "keyboard_in": lambda: self.keyboard,
            "in_menu": lambda h: self.menu,
            "store_content": lambda h: self.windows[h].content if h in self.windows else set(),
            "controls": lambda h: self.windows[h].controls if h in self.windows else [],
            "drop_selected": lambda h: self.dropped.append(h) is None,
            "keyboard_elsewhere": lambda h: self.elsewhere,
            "web_frame": lambda h: self._class(h).startswith("CHROME_WIDGETWIN"),
            "has_class": lambda h, *names: False,
        }
        for name, does in patches.items():
            monkeypatch.setattr(win32_ui, name, does)
        monkeypatch.setattr(win32_uia, "holder", lambda: self.holder)
        monkeypatch.setattr(win32_uia, "focused", lambda window: None)
        monkeypatch.setattr(private_windows, "process_exe", self.exes.get)
        monkeypatch.setattr(
            private_windows,
            "window_owner_and_title",
            lambda h: (
                (self.windows[h].pid, self.windows[h].title) if h in self.windows else (0, "")
            ),
        )
        monkeypatch.setattr(private_windows, "window_family", lambda h: {h})
        monkeypatch.setattr(private_windows, "visible_windows", lambda minimized=False: [])

    def _class(self, hwnd: int) -> str:
        return self.windows[hwnd].cls.upper() if hwnd in self.windows else ""

    def opened_over(self, hwnd: int) -> list[Popup]:
        found = []
        for h, w in self.windows.items():
            at = w.owner
            while at and at != hwnd:
                at = self.windows[at].owner if at in self.windows else 0
            look = Look(w.cls, w.title, w.style, w.ex_style, w.enabled)
            if at == hwnd and h != hwnd and win32_ui.is_dialog(look):
                found.append(Popup(h, w.title, w.pid))
        return found

    def waiting_over(self, hwnd: int) -> tuple[int, str] | None:
        if hwnd not in self.windows or self.windows[hwnd].enabled:
            return None
        return next(((p.hwnd, p.title) for p in self.opened_over(hwnd)), None)
