"""Where the keyboard cursor is, and putting it in a named box (ADR-0069).

cua-driver does not report the focused control on Windows, and it gives a box that is only a
group (a field for names or tags in many web-based apps) no number, so nothing could type into
it. Windows UI Automation answers both. It is called through ``ctypes``, as the app catalog does
with the shell (ADR-0063), so it adds no dependency. It only finds, focuses, scrolls to a control
and reports: it never presses or types. Off Windows every call finds nothing.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

# UI Automation control types a person types into, or that a web-based app uses as such a box.
_TYPES = {50003: "ComboBox", 50004: "Edit", 50025: "Custom", 50026: "Group", 50030: "Document",
          50033: "Pane"}  # fmt: skip
# What a person presses, with the roles as the driver names them.
_PRESSED = {"Button": 50000, "CheckBox": 50002, "ComboBox": 50003, "Hyperlink": 50005,
            "Image": 50006, "ListItem": 50007, "MenuItem": 50011, "RadioButton": 50013,
            "TabItem": 50019, "TreeItem": 50024, "DataItem": 50029,
            "SplitButton": 50031}  # fmt: skip
# Every control type, as the driver names it (UIA_ControlTypeIds 50000-50040).
_ALL_TYPES = dict(enumerate([
    "Button", "Calendar", "CheckBox", "ComboBox", "Edit", "Hyperlink", "Image", "ListItem",
    "List", "Menu", "MenuBar", "MenuItem", "ProgressBar", "RadioButton", "ScrollBar", "Slider",
    "Spinner", "StatusBar", "Tab", "TabItem", "Text", "ToolBar", "ToolTip", "Tree", "TreeItem",
    "Custom", "Group", "Thumb", "DataGrid", "DataItem", "Document", "SplitButton", "Window",
    "Pane", "Header", "HeaderItem", "Table", "TitleBar", "Separator", "SemanticZoom", "AppBar",
], start=50000))  # fmt: skip
# What the tab strip of a browser is inside of.
_FRAME = frozenset({"Window", "Pane", "Group", "Tab", "Custom", "ToolBar", "TitleBar"})
SECONDS = 3.0


@dataclass(frozen=True)
class Focusable:
    """A control that can hold the keyboard cursor."""

    role: str  # "" for one that is not a field or a box, such as a button
    name: str
    focusable: bool = True
    password: bool = False
    enabled: bool = True
    text: bool = False  # it says it holds text, so keys in it are text and not shortcuts
    runtime: tuple[int, ...] = ()


def _same_focus(window: int, foreground: int, wanted: Focusable, actual: Focusable) -> bool:
    """The exact live descendant previously located in the intended foreground window."""
    return window == foreground and _same_control(wanted, actual)


def _same_control(wanted: Focusable, actual: Focusable) -> bool:
    return (
        bool(wanted.runtime)
        and actual.runtime == wanted.runtime
        and actual.name == wanted.name
        and actual.role == wanted.role
        and actual.enabled
        and not actual.password
        and (not wanted.text or actual.text)
    )


def boxes(window: int, name: str) -> list[Focusable]:
    """The fields and boxes of ``window`` with exactly this name that can take the cursor."""
    if sys.platform != "win32":
        return []
    return _run(lambda: _boxes(window, name)) or []


def focus(window: int, box: Focusable) -> bool:
    """Put the cursor in ``box``; True only when Windows then says it is there."""
    if sys.platform != "win32":
        return False
    return bool(_run(lambda: _focus(window, box)))


def reveal(window: int, role: str, name: str, at: int, count: int) -> bool:
    """Scroll a control into sight when it is out of it; True when it was scrolled. It is the one
    at place ``at`` of the ``count`` with this role and name; with another count, nothing."""
    if sys.platform != "win32" or role not in _PRESSED or not name:
        return False
    return bool(_run(lambda: _reveal(window, _PRESSED[role], name, at, count)))


def contents(window: int, role: str, name: str) -> list[list[tuple[str, str]]] | None:
    """For each container of ``window`` with this role and exact name, in the window's order, the
    role and name of every control really inside it. A window read leaves out boxes without a
    name, so it cannot tell where a dialog of a web page ends (2026-12-14). None when Windows
    does not answer."""
    if sys.platform != "win32" or role not in _ALL_TYPES.values() or not name:
        return None
    return _run(lambda: _contents(window, role, name))


def inner_name(window: int) -> str | None:
    """The name a program gives the inside of its window for screen readers, "" when it has
    none. Browsers say there that a window is private, and most leave it out of the title.
    None when Windows does not answer."""
    if sys.platform != "win32":
        return None
    return _run(lambda: _inner_name(window))


def tabs(window: int) -> list[tuple[str, bool]]:
    """The tabs in the frame of a browser window, in order: name, and whether it shows. The
    pages themselves are not looked into."""
    if sys.platform != "win32":
        return []
    return _run(lambda: _tabs(window)) or []


def focused(window: int) -> Focusable | None:
    """The control with the cursor, when it belongs to the program of ``window``."""
    if sys.platform != "win32":
        return None
    return _run(lambda: _focused(window))


@dataclass(frozen=True)
class Holder:
    """What has the keyboard now, in whatever program it is."""

    pid: int
    role: str  # as the driver names it
    name: str = ""
    password: bool = False


def holder() -> Holder | None:
    """What has the keyboard, or None when Windows does not say."""
    if sys.platform != "win32":
        return None
    return _run(_holder)


def _run[T](job: Callable[[], T]) -> T | None:
    """A call into another app can wait for it, so it gets its own thread and a limit."""
    if sys.platform != "win32":
        return None
    out: list[T] = []

    def work() -> None:
        ole32.CoInitializeEx(None, 0)
        try:
            out.append(job())
        except OSError:
            pass  # the app closed or refused: nothing found
        finally:
            ole32.CoUninitialize()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(SECONDS)
    return out[0] if out else None


if sys.platform == "win32":
    import ctypes
    import uuid
    from ctypes import wintypes

    ole32 = ctypes.WinDLL("ole32")
    oleaut32 = ctypes.WinDLL("oleaut32")
    oleaut32.SysAllocString.restype = ctypes.c_void_p
    oleaut32.SysAllocString.argtypes = [ctypes.c_wchar_p]
    oleaut32.SysFreeString.restype = None
    oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
    oleaut32.SafeArrayDestroy.argtypes = [ctypes.c_void_p]
    oleaut32.SafeArrayGetUBound.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(wintypes.LONG),
    ]  # fmt: skip
    oleaut32.SafeArrayGetElement.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.LONG), ctypes.c_void_p,
    ]  # fmt: skip
    ole32.CoCreateInstance.restype = ctypes.HRESULT
    POINTER = ctypes.POINTER(ctypes.c_void_p)
    CUIAUTOMATION = "ff48dba4-60ef-4201-aa87-54103eef594e"
    IUIAUTOMATION = "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"
    NAME, TEXT_PATTERN, VALUE_PATTERN = 30005, 30040, 30043  # property ids
    SCROLL_ITEM = 10017  # pattern id
    ISCROLLITEM = "b488300f-d015-4f19-9c29-bb595e3645ef"
    CHILDREN, DESCENDANTS = 2, 4
    MAX_CONTENTS = 2000  # a dialog with more is read no further
    MAX_FRAME = 600  # controls around a page; more than that is not a browser's frame
    SELECTED = 30079  # property id: SelectionItem.IsSelected

    class VARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort),
            ("reserved", ctypes.c_ushort * 3),
            ("value", ctypes.c_void_p),
            ("more", ctypes.c_void_p),
        ]

    def _guid(text: str) -> ctypes.Array[ctypes.c_char]:
        return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)

    def _call(obj: ctypes.c_void_p, slot: int, *args: object, types: tuple = ()) -> None:
        """Call a method of a COM object by its place in the interface (uiautomationclient.h)."""
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[slot])(obj, *args)

    def _get[C](obj: ctypes.c_void_p, slot: int, kind: type[C]) -> C:
        out = kind()
        _call(obj, slot, ctypes.byref(out), types=(ctypes.POINTER(kind),))  # type: ignore[arg-type]
        return out

    class _Com:
        """Releases every COM object it was given at the end."""

        def __init__(self) -> None:
            self.held: list[ctypes.c_void_p] = []

        def __enter__(self) -> _Com:
            return self

        def __exit__(self, *_: object) -> None:
            for obj in reversed(self.held):
                table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)

        def keep(self, obj: ctypes.c_void_p) -> ctypes.c_void_p:
            if not obj.value:
                raise OSError("UI Automation returned nothing")
            self.held.append(obj)
            return obj

        def automation(self) -> ctypes.c_void_p:
            out = ctypes.c_void_p()
            ole32.CoCreateInstance(
                _guid(CUIAUTOMATION), None, 1, _guid(IUIAUTOMATION), ctypes.byref(out)
            )
            return self.keep(out)

        def named(self, window: int, name: str) -> list[ctypes.c_void_p]:
            auto = self.automation()
            root, found, rule = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            _call(auto, 6, window, ctypes.byref(root), types=(wintypes.HWND, POINTER))
            self.keep(root)
            text = oleaut32.SysAllocString(name)
            try:
                want = VARIANT(vt=8, value=text)
                _call(auto, 23, NAME, want, ctypes.byref(rule),
                      types=(ctypes.c_int, VARIANT, POINTER))  # fmt: skip
            finally:
                oleaut32.SysFreeString(text)
            self.keep(rule)
            _call(root, 6, DESCENDANTS, rule, ctypes.byref(found),
                  types=(ctypes.c_int, ctypes.c_void_p, POINTER))  # fmt: skip
            self.keep(found)
            out = []
            for i in range(_get(found, 3, ctypes.c_int).value):
                el = ctypes.c_void_p()
                _call(found, 4, i, ctypes.byref(el), types=(ctypes.c_int, POINTER))
                out.append(self.keep(el))
            return out

    def _flag(el: ctypes.c_void_p, prop: int) -> bool:
        out = VARIANT()
        _call(el, 10, prop, ctypes.byref(out), types=(ctypes.c_int, ctypes.POINTER(VARIANT)))
        return out.vt == 11 and bool((out.value or 0) & 0xFFFF)  # VT_BOOL

    def _runtime(el: ctypes.c_void_p) -> tuple[int, ...]:
        array = _get(el, 4, ctypes.c_void_p)
        if not array.value:
            return ()
        try:
            last, item, out = wintypes.LONG(), wintypes.LONG(), []
            oleaut32.SafeArrayGetUBound(array, 1, ctypes.byref(last))
            for i in range(last.value + 1):
                oleaut32.SafeArrayGetElement(
                    array, ctypes.byref(wintypes.LONG(i)), ctypes.byref(item)
                )
                out.append(item.value)
            return tuple(out)
        finally:
            oleaut32.SafeArrayDestroy(array)

    def _describe(el: ctypes.c_void_p) -> Focusable:
        raw = _get(el, 23, ctypes.c_void_p)
        name = ctypes.wstring_at(raw.value) if raw.value else ""
        oleaut32.SysFreeString(raw)
        return Focusable(
            role=_TYPES.get(_get(el, 21, ctypes.c_int).value, ""),
            name=name,
            focusable=bool(_get(el, 27, wintypes.BOOL).value),
            password=bool(_get(el, 35, wintypes.BOOL).value),
            enabled=bool(_get(el, 28, wintypes.BOOL).value),
            text=_flag(el, TEXT_PATTERN) or _flag(el, VALUE_PATTERN),
            runtime=_runtime(el),
        )

    def _boxes(window: int, name: str) -> list[Focusable]:
        with _Com() as com:
            found = [_describe(el) for el in com.named(window, name)]
            return [b for b in found if b.role and b.focusable and b.enabled]

    def _focus(window: int, box: Focusable) -> bool:
        with _Com() as com:
            same = [el for el in com.named(window, box.name) if _runtime(el) == box.runtime]
            if len(same) != 1 or not box.runtime:
                return False
            # WebView controls can belong to a renderer process. Requiring the
            # top-level PID rejects the correct control, while PID alone also
            # permits other windows of the same app. Verify the actual descendant.
            if not _same_control(box, _describe(same[0])):
                return False
            _call(same[0], 3)  # SetFocus
            auto = com.automation()
            for wait in (0, 0.03, 0.08, 0.15):
                if wait:
                    time.sleep(wait)
                el = ctypes.c_void_p()
                _call(auto, 8, ctypes.byref(el), types=(POINTER,))
                if _runtime(com.keep(el)) != box.runtime:
                    continue
                return _same_focus(
                    window, ctypes.windll.user32.GetForegroundWindow(), box, _describe(el)
                )
        return False

    def _reveal(window: int, kind: int, name: str, at: int, count: int) -> bool:
        with _Com() as com:
            alike = [
                el for el in com.named(window, name) if _get(el, 21, ctypes.c_int).value == kind
            ]
            if len(alike) != count or not _get(alike[at], 38, wintypes.BOOL).value:
                return False
            item = ctypes.c_void_p()
            _call(alike[at], 14, SCROLL_ITEM, _guid(ISCROLLITEM), ctypes.byref(item),
                  types=(ctypes.c_int, ctypes.c_char_p, POINTER))  # fmt: skip
            _call(com.keep(item), 3)  # ScrollIntoView
            return True

    def _name(el: ctypes.c_void_p) -> str:
        raw = _get(el, 23, ctypes.c_void_p)
        name = ctypes.wstring_at(raw.value) if raw.value else ""
        oleaut32.SysFreeString(raw)
        return name

    def _contents(window: int, role: str, name: str) -> list[list[tuple[str, str]]]:
        with _Com() as com:
            auto, out = com.automation(), []
            view = ctypes.c_void_p()
            _call(auto, 18, ctypes.byref(view), types=(POINTER,))  # get_ControlViewCondition
            com.keep(view)
            for box in com.named(window, name):
                if _ALL_TYPES.get(_get(box, 21, ctypes.c_int).value) != role:
                    continue
                found = ctypes.c_void_p()
                _call(box, 6, DESCENDANTS, view, ctypes.byref(found),
                      types=(ctypes.c_int, ctypes.c_void_p, POINTER))  # fmt: skip
                com.keep(found)
                inner = []
                for i in range(min(_get(found, 3, ctypes.c_int).value, MAX_CONTENTS)):
                    el = ctypes.c_void_p()
                    _call(found, 4, i, ctypes.byref(el), types=(ctypes.c_int, POINTER))
                    com.keep(el)
                    kind = _ALL_TYPES.get(_get(el, 21, ctypes.c_int).value, "")
                    inner.append((kind, _name(el)))
                out.append(inner)
            return out

    def _inner_name(window: int) -> str:
        with _Com() as com:
            auto, root, walker = com.automation(), ctypes.c_void_p(), ctypes.c_void_p()
            _call(auto, 6, window, ctypes.byref(root), types=(wintypes.HWND, POINTER))
            _call(auto, 14, ctypes.byref(walker), types=(POINTER,))  # get_ControlViewWalker
            com.keep(walker)
            at, step = com.keep(root), 4  # GetFirstChildElement, then GetNextSiblingElement
            for _ in range(4):
                el = ctypes.c_void_p()
                _call(walker, step, at, ctypes.byref(el), types=(ctypes.c_void_p, POINTER))
                if not el.value:
                    break
                at, step = com.keep(el), 6
                if name := _name(el).strip():
                    return name
            return ""

    def _tabs(window: int) -> list[tuple[str, bool]]:
        with _Com() as com:
            auto, root, view = com.automation(), ctypes.c_void_p(), ctypes.c_void_p()
            _call(auto, 6, window, ctypes.byref(root), types=(wintypes.HWND, POINTER))
            _call(auto, 18, ctypes.byref(view), types=(POINTER,))  # get_ControlViewCondition
            com.keep(view)
            out, waiting, seen = [], [com.keep(root)], 0
            while waiting and seen < MAX_FRAME:
                found = ctypes.c_void_p()
                _call(waiting.pop(0), 6, CHILDREN, view, ctypes.byref(found),
                      types=(ctypes.c_int, ctypes.c_void_p, POINTER))  # fmt: skip
                com.keep(found)
                for i in range(_get(found, 3, ctypes.c_int).value):
                    el = ctypes.c_void_p()
                    _call(found, 4, i, ctypes.byref(el), types=(ctypes.c_int, POINTER))
                    com.keep(el)
                    seen += 1
                    kind = _ALL_TYPES.get(_get(el, 21, ctypes.c_int).value, "")
                    if kind == "TabItem":
                        out.append((_name(el), _flag(el, SELECTED)))
                    elif kind in _FRAME:  # never a page, which is a Document
                        waiting.append(el)
            return [t for t in out if t[0].strip()]

    def _focused(window: int) -> Focusable | None:
        owner = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        with _Com() as com:
            el = ctypes.c_void_p()
            _call(com.automation(), 8, ctypes.byref(el), types=(POINTER,))
            com.keep(el)
            if _get(el, 20, ctypes.c_int).value != owner.value:
                return None  # another app has the cursor: not this window's business
            return _describe(el)

    def _holder() -> Holder:
        with _Com() as com:
            el = ctypes.c_void_p()
            _call(com.automation(), 8, ctypes.byref(el), types=(POINTER,))
            com.keep(el)
            found = _describe(el)
            role = _ALL_TYPES.get(_get(el, 21, ctypes.c_int).value, "")
            return Holder(_get(el, 20, ctypes.c_int).value, role, found.name, found.password)
