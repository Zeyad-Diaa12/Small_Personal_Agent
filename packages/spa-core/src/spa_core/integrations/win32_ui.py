"""What Windows itself says about a window's controls, without UI Automation (ADR-0038).

UI Automation can stop answering for an app: a dialog opened by an accessibility Invoke keeps
that Invoke waiting until the dialog closes, and the app's tree does not answer meanwhile. The
window manager still knows each classic control's class, text, style and focus, and reads them
without the app's help. SPA uses this only to describe a window the task is already working in,
so the model can answer the dialog with keys, and to recognise classic tab controls and list
boxes, whose tabs and items an accessibility Select or Invoke does not choose (WinForms, Win32).

Only reads, never input; password fields never show their text. Off Windows it finds nothing.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

MAX_CONTROLS = 30
MAX_TEXT = 120


@dataclass(frozen=True)
class Control:
    kind: str  # "Text", "Field", "Button", "Check box", "Option", "Drop-down", "List"
    text: str
    focused: bool = False
    default: bool = False
    password: bool = False

    def describe(self) -> str:
        if self.password:
            shown = f"{self.kind} (password, not shown)"
        else:
            shown = f'{self.kind} "{self.text}"' if self.text else self.kind
        marks = [m for m, on in (("has the focus", self.focused), ("default", self.default)) if on]
        return shown + (f" ({', '.join(marks)})" if marks else "")


def _kind(cls: str, style: int) -> str | None:
    name = cls.upper()
    if "BUTTON" in name:
        low = style & 0xF
        if low in (2, 3, 5, 6):
            return "Check box"
        if low in (4, 9):
            return "Option"
        if low == 7:  # a group box frames other controls
            return "Text"
        return "Button"
    if "EDIT" in name or "RICHEDIT" in name:
        return "Field"
    if "STATIC" in name:
        return "Text"
    if "COMBOBOX" in name:
        return "Drop-down"
    if "LISTBOX" in name or "SYSLISTVIEW32" in name:
        return "List"
    return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumChildWindows.argtypes = [wintypes.HWND, _ENUM, wintypes.LPARAM]
    _user32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    class _GuiThreadInfo(ctypes.Structure):
        _fields_ = [  # the Win32 GUITHREADINFO layout
            ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
            ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
            ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
            ("rcCaret", wintypes.RECT),
        ]  # fmt: skip

    _user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GuiThreadInfo)]
    _GWL_STYLE = -16
    _ES_PASSWORD = 0x20
    _BS_DEFPUSHBUTTON = 1

    def _class(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _text(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(512)
        _user32.InternalGetWindowText(hwnd, buf, 512)  # never waits for the app
        return " ".join(buf.value.replace("&", "").split())[:MAX_TEXT]

    def _children(hwnd: int) -> list[int]:
        found: list[int] = []

        def add(child: int, _: int) -> bool:
            found.append(int(child))
            return len(found) < 500

        _user32.EnumChildWindows(hwnd, _ENUM(add), 0)
        return found

    def _focus(hwnd: int) -> int | None:
        thread = _user32.GetWindowThreadProcessId(hwnd, None)
        info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
        if thread and _user32.GetGUIThreadInfo(thread, ctypes.byref(info)) and info.hwndFocus:
            return int(info.hwndFocus)
        return None

    def owner_of(hwnd: int) -> int | None:
        """The process a window belongs to."""
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value or None

    def controls(hwnd: int) -> list[Control]:
        """The classic controls a window shows, in their order, read from the window manager."""
        if not _user32.IsWindow(hwnd):
            return []
        focus = _focus(hwnd)
        out: list[Control] = []
        for child in _children(hwnd):
            if not _user32.IsWindowVisible(child):
                continue
            style = _user32.GetWindowLongW(child, _GWL_STYLE) & 0xFFFFFFFF
            kind = _kind(_class(child), style)
            if kind is None:
                continue
            password = kind == "Field" and bool(style & _ES_PASSWORD)
            text = "" if password else _text(child)
            if kind == "Text" and not text:
                continue
            default = kind == "Button" and (style & 0xF) == _BS_DEFPUSHBUTTON
            out.append(Control(kind, text, child == focus, default, password))
            if len(out) >= MAX_CONTROLS:
                break
        return out

    def windows_of(pid: int) -> list[tuple[int, str]]:
        """(handle, title) of a process's visible top-level windows, front first."""
        found: list[tuple[int, str]] = []

        def add(hwnd: int, _: int) -> bool:
            owner = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and _user32.IsWindowVisible(hwnd):
                found.append((int(hwnd), _text(hwnd)))
            return True

        _user32.EnumWindows(_ENUM(add), 0)  # top to bottom in z-order
        return found

    _user32.IsWindowEnabled.argtypes = [wintypes.HWND]

    def waiting_over(hwnd: int) -> tuple[int, str] | None:
        """The window of the same app that waits for an answer while ``hwnd`` is disabled by
        it (a modal dialog), as (handle, title); None when ``hwnd`` takes input."""
        if not _user32.IsWindow(hwnd) or _user32.IsWindowEnabled(hwnd):
            return None
        owner = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        for other, title in windows_of(owner.value):
            if other != hwnd and _user32.IsWindowEnabled(other):
                return other, title
        return None

    def web_frame(hwnd: int) -> bool:
        """A Chromium app can have its renderer detached while the window is occluded."""
        return _class(hwnd).upper() == "CHROME_WIDGETWIN_1"

    def has_class(hwnd: int, *needles: str) -> bool:
        """Whether a window holds a classic control whose class name contains one of
        ``needles`` (upper case): ``SYSTABCONTROL32`` for tabs, ``LISTBOX`` for list boxes
        (Win32 classes, which WinForms uses too)."""
        return any(n in _class(c).upper() for c in _children(hwnd) for n in needles)

    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    _user32.WindowFromPoint.argtypes = [wintypes.POINT]
    _user32.WindowFromPoint.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _GW_OWNER = 4
    _PER_MONITOR_V2 = ctypes.c_void_p(-4)
    _GA_ROOT = 2
    _GWL_EXSTYLE = -20
    _WS_EX_TOPMOST = 0x8
    _user32.GetWindowDpiAwarenessContext.argtypes = [wintypes.HWND]
    _user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

    def logical_ratio(hwnd: int) -> float:
        """Logical pixels per physical pixel for a legacy window on a scaled monitor."""
        context = _user32.GetWindowDpiAwarenessContext(hwnd)
        if not context:
            return 1.0
        physical, logical = wintypes.RECT(), wintypes.RECT()
        with physical_pixels():
            if not _user32.GetWindowRect(hwnd, ctypes.byref(physical)):
                return 1.0
        previous = _user32.SetThreadDpiAwarenessContext(context)
        if not previous:
            return 1.0
        try:
            if not _user32.GetWindowRect(hwnd, ctypes.byref(logical)):
                return 1.0
            return (logical.right - logical.left) / max(1, physical.right - physical.left)
        finally:
            _user32.SetThreadDpiAwarenessContext(previous)

    @contextmanager
    def physical_pixels() -> Iterator[None]:
        """Positions in this block are real screen pixels, whatever the display's scale."""
        before = _user32.SetThreadDpiAwarenessContext(_PER_MONITOR_V2)
        try:
            yield
        finally:
            if before:
                _user32.SetThreadDpiAwarenessContext(before)

    def covered_by(hwnd: int, x: int, y: int) -> str | None:
        """The title of an always-on-top window over a point of ``hwnd``: it stays there when
        ``hwnd`` comes to the front, and would take a real click. The window's own menus and
        drop-down lists do not count: it owns them, or they have no title."""
        with physical_pixels():
            hit = _user32.WindowFromPoint(wintypes.POINT(x, y))
            root = _user32.GetAncestor(hit, _GA_ROOT) if hit else None
        if not root:
            return "an unidentified window"
        if root == hwnd:
            return None
        own = owner_of(root) == owner_of(hwnd)
        if own and (not _text(root) or _user32.GetWindow(root, _GW_OWNER) == hwnd):
            return None
        topmost = _user32.GetWindowLongW(root, _GWL_EXSTYLE) & _WS_EX_TOPMOST
        return (_text(root) or "another window") if topmost else None

else:

    def logical_ratio(hwnd: int) -> float:
        return 1.0

    def owner_of(hwnd: int) -> int | None:
        return None

    @contextmanager
    def physical_pixels() -> Iterator[None]:
        yield

    def covered_by(hwnd: int, x: int, y: int) -> str | None:
        return None

    def controls(hwnd: int) -> list[Control]:
        return []

    def windows_of(pid: int) -> list[tuple[int, str]]:
        return []

    def web_frame(hwnd: int) -> bool:
        return False

    def has_class(hwnd: int, *needles: str) -> bool:
        return False

    def waiting_over(hwnd: int) -> tuple[int, str] | None:
        return None
