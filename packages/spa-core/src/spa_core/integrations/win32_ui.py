"""What Windows itself says about a window's controls, without UI Automation (ADR-0038).

UI Automation can stop answering for an app: a dialog opened by an accessibility Invoke keeps
that Invoke waiting until the dialog closes, and the app's tree does not answer meanwhile. The
window manager still knows each classic control's class, text, style and focus, and reads them
without the app's help. Only what a field holds now has to be asked of the app, which gets a
moment to answer. SPA uses this only to describe a window the task is already working in,
so the model can answer the dialog with keys, and to recognise classic tab controls and list
boxes, whose tabs and items an accessibility Select or Invoke does not choose (WinForms, Win32).

It also tells which window is open over another one, which one is in front and what has the
keyboard, before SPA sends keys to a window itself (ADR-0076).

Only reads, apart from ``drop_selected``, which clears the way for text SPA is about to type.
Password fields never show their text. Off Windows it finds nothing.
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


@dataclass(frozen=True)
class Popup:
    """A window that is open over another one and can take an answer."""

    hwnd: int
    title: str
    pid: int


@dataclass(frozen=True)
class Look:
    """What the window manager says about a window, to tell a dialog from a hint or a menu."""

    cls: str
    title: str
    style: int
    ex_style: int
    enabled: bool = True
    empty: bool = False  # it has no size


_CAPTION = 0x00C00000
_TRANSPARENT, _NOACTIVATE, _DIALOG_FRAME = 0x20, 0x0800_0000, 0x1
# Hints, menus, open drop-down lists, input helpers and shadows, by how their class begins.
_PASSING = ("TOOLTIPS_CLASS", "#32768", "COMBOLBOX", "MSCTFIME", "SYSSHADOW")
# The window Windows itself puts around a Store app, whose content is another process.
STORE_FRAME, _STORE_CONTENT = "APPLICATIONFRAMEWINDOW", "WINDOWS.UI.CORE.COREWINDOW"


def is_dialog(look: Look, *, blocks: bool = False) -> bool:
    """Whether an owned window waits for an answer. ``blocks``: the window it belongs to is
    disabled, so even one without a title or a frame does."""
    cls = look.cls.upper()
    if not look.enabled or look.empty or cls == "IME" or cls.startswith(_PASSING):
        return False
    if look.ex_style & (_TRANSPARENT | _NOACTIVATE):
        return False  # a click goes through it, or it never takes the keyboard
    framed = look.style & _CAPTION == _CAPTION or look.ex_style & _DIALOG_FRAME
    return bool(blocks or look.title or framed)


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
    _user32.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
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
    _user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
        wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
    ]  # fmt: skip
    _WM_GETTEXT, _WM_CLEAR, _EM_GETSEL = 0xD, 0x303, 0xB0
    _ABORT_IF_HUNG = 2
    _ANSWER_MS = 200
    _GWL_STYLE = -16
    _ES_PASSWORD = 0x20
    _ES_READONLY = 0x800
    _BS_DEFPUSHBUTTON = 1
    _MENU_MODES = 0x4 | 0x8 | 0x10  # a menu, the system menu, a pop-up menu
    _user32.GetForegroundWindow.restype = wintypes.HWND

    def _class(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _text(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(512)
        _user32.InternalGetWindowText(hwnd, buf, 512)  # never waits for the app
        return " ".join(buf.value.replace("&", "").split())[:MAX_TEXT]

    def _ask(hwnd: int, message: int, first: int = 0, second: int = 0) -> int | None:
        """A control's own answer. None when its app does not give one in time."""
        answer = ctypes.c_size_t()
        done = _user32.SendMessageTimeoutW(
            hwnd, message, first, second, _ABORT_IF_HUNG, _ANSWER_MS, ctypes.byref(answer)
        )
        return answer.value if done else None

    def _held(hwnd: int) -> str | None:
        """What a field holds now: the window manager keeps only the text it was made with."""
        buf = ctypes.create_unicode_buffer(512)
        if _ask(hwnd, _WM_GETTEXT, 512, ctypes.addressof(buf)) is None:
            return None
        return " ".join(buf.value.split())[:MAX_TEXT]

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
        answers = True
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
            if answers and not password and kind in ("Field", "Drop-down"):
                held = _held(child)
                answers = held is not None
                text = text if held is None else held
            if kind == "Text" and not text:
                continue
            default = kind == "Button" and (style & 0xF) == _BS_DEFPUSHBUTTON
            out.append(Control(kind, text, child == focus, default, password))
            if len(out) >= MAX_CONTROLS:
                break
        return out

    def _fields(hwnd: int) -> list[int]:
        return [
            c
            for c in _children(hwnd)
            if _user32.IsWindowVisible(c) and _kind(_class(c), 0) == "Field"
        ]

    def _inside(hwnd: int, other: int) -> bool:
        return other == hwnd or bool(_user32.IsChild(hwnd, other))

    def keyboard_elsewhere(hwnd: int) -> bool:
        """Whether text sent to this window would miss its fields, because another window of the
        same program still has the keyboard: a dialog that opened behind its main window."""
        focus = _focus(hwnd) if _user32.IsWindow(hwnd) else None
        return focus is not None and not _inside(hwnd, focus) and bool(_fields(hwnd))

    def drop_selected(hwnd: int) -> bool:
        """Delete the text that typing into the window would replace: what is selected in the
        field that has the focus, or in its only one. True when there was some."""
        if not _user32.IsWindow(hwnd):  # 0 would mean every window there is
            return False
        fields = _fields(hwnd)
        focus = _focus(hwnd)
        if len(fields) == 1 and (focus is None or not _inside(hwnd, focus)):
            focus = fields[0]
        if focus not in fields:
            return False
        if _user32.GetWindowLongW(focus, _GWL_STYLE) & (_ES_PASSWORD | _ES_READONLY):
            return False
        span = _ask(focus, _EM_GETSEL)
        if span is None or span & 0xFFFF == span >> 16 & 0xFFFF:
            return False
        return _ask(focus, _WM_CLEAR) is not None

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
        pid = owner_of(hwnd)
        for popup in opened_over(hwnd):
            if popup.pid == pid:
                return popup.hwnd, popup.title
        if pid is None or class_of(hwnd) == STORE_FRAME:
            return None  # one process frames every Store app: the others are not this one's
        for other, title in windows_of(pid):
            if other != hwnd and is_dialog(_look(other), blocks=True):
                return other, title
        return None

    def is_disabled(hwnd: int) -> bool:
        """Whether a window takes no input, as it does while its dialog is open."""
        return bool(_user32.IsWindow(hwnd)) and not _user32.IsWindowEnabled(hwnd)

    def opened_over(hwnd: int) -> list[Popup]:
        """The windows of any program that ``hwnd`` opened, itself or through another of them,
        and that wait for an answer; front first."""
        if not _user32.IsWindow(hwnd):
            return []
        blocks = is_disabled(hwnd)
        popup = _user32.GetWindow(hwnd, _GW_ENABLEDPOPUP)
        found: list[Popup] = []

        def add(other: int, _: int) -> bool:
            if other != hwnd and _user32.IsWindowVisible(other):
                mine = other == popup or _opened_by(other, hwnd)
                if mine and is_dialog(_look(other), blocks=blocks):
                    found.append(Popup(int(other), _text(other), owner_of(other) or 0))
            return True

        _user32.EnumWindows(_ENUM(add), 0)
        return found

    def _opened_by(hwnd: int, wanted: int) -> bool:
        for _ in range(8):  # a dialog's own dialog, and so on
            hwnd = _user32.GetWindow(hwnd, _GW_OWNER)
            if not hwnd or hwnd == wanted:
                return bool(hwnd)
        return False

    def exists(hwnd: int) -> bool:
        return bool(_user32.IsWindow(hwnd))

    def title_of(hwnd: int) -> str:
        return _text(hwnd)

    def class_of(hwnd: int) -> str:
        return _class(hwnd).upper()

    def in_front() -> int | None:
        """The window that gets the user's keys now."""
        return _user32.GetForegroundWindow() or None

    def keyboard_in() -> tuple[int, int] | None:
        """(top-level window, process) of the part that has the keyboard in the window in
        front, or None when the window manager does not say."""
        info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
        if not _user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndFocus:
            return None
        root = _user32.GetAncestor(info.hwndFocus, _GA_ROOT)
        return (int(root), owner_of(info.hwndFocus) or 0) if root else None

    def in_menu(hwnd: int) -> bool:
        """Whether a menu of the window is open, which would take the keys."""
        thread = _user32.GetWindowThreadProcessId(hwnd, None)
        info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
        if not thread or not _user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
            return False
        return bool(info.flags & _MENU_MODES)

    def store_content(hwnd: int) -> set[int]:
        """The processes of the Store app a frame window shows; empty for any other window."""
        if class_of(hwnd) != STORE_FRAME:
            return set()
        inside = [c for c in _children(hwnd) if class_of(c) == _STORE_CONTENT]
        return {owner_of(c) or 0 for c in inside if _user32.GetAncestor(c, _GA_PARENT) == hwnd}

    def _look(hwnd: int) -> Look:
        rect = wintypes.RECT()
        sized = _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return Look(
            _class(hwnd),
            _text(hwnd),
            _user32.GetWindowLongW(hwnd, _GWL_STYLE) & 0xFFFFFFFF,
            _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & 0xFFFFFFFF,
            enabled=bool(_user32.IsWindowEnabled(hwnd)),
            empty=not sized or rect.right <= rect.left or rect.bottom <= rect.top,
        )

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
    _GW_OWNER, _GW_ENABLEDPOPUP = 4, 6
    _PER_MONITOR_V2 = ctypes.c_void_p(-4)
    _GA_PARENT, _GA_ROOT = 1, 2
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

    def keyboard_elsewhere(hwnd: int) -> bool:
        return False

    def drop_selected(hwnd: int) -> bool:
        return False

    def windows_of(pid: int) -> list[tuple[int, str]]:
        return []

    def web_frame(hwnd: int) -> bool:
        return False

    def has_class(hwnd: int, *needles: str) -> bool:
        return False

    def waiting_over(hwnd: int) -> tuple[int, str] | None:
        return None

    def is_disabled(hwnd: int) -> bool:
        return False

    def opened_over(hwnd: int) -> list[Popup]:
        return []

    def exists(hwnd: int) -> bool:
        return False

    def title_of(hwnd: int) -> str:
        return ""

    def class_of(hwnd: int) -> str:
        return ""

    def in_front() -> int | None:
        return None

    def keyboard_in() -> tuple[int, int] | None:
        return None

    def in_menu(hwnd: int) -> bool:
        return False

    def store_content(hwnd: int) -> set[int]:
        return set()
