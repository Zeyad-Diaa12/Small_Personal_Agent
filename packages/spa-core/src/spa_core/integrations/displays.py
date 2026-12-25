"""A picture of every connected display, and what is in front on each (ADR-0081).

cua-driver's ``get_desktop_state`` captures the main display only and does not say that others
exist, so a model asked about a second one described the first. SPA counts the displays itself,
says how they lie, and takes the pictures itself as soon as there is more than one. Pictures stay
in memory. Windows only for now; elsewhere the driver's answer stays as it is (ADR-0005).
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from spa_core.integrations import browser_tabs, private_windows, windows_apps
from spa_core.integrations.browser.installed import kind_of
from spa_core.integrations.cua_grounding import quote
from spa_core.integrations.win32_ui import physical_pixels
from spa_core.tools.base import ToolFailed

MAX_SHOWN = 3  # pictures in one answer: each costs the model up to about 1,000 tokens
MAX_WINDOWS = 5  # named for each display
MAX_REST = 12  # named of those not in sight
MAX_TITLE = 80
_COVERS = 0.95  # of a display's work area: what lies behind such a window is not in sight

Box = tuple[int, int, int, int]  # left, top, right and bottom in real screen pixels


@dataclass(frozen=True)
class Display:
    """A connected display. The main one is number 1, the others follow from left to right."""

    number: int
    box: Box
    work: Box  # without the taskbar

    @property
    def width(self) -> int:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> int:
        return self.box[3] - self.box[1]


@dataclass(frozen=True)
class Open:
    """An open window, the front one first in every list."""

    program: str
    title: str
    box: Box
    handle: int = 0
    minimized: bool = False
    browser: bool = False  # one whose tabs SPA names

    def said(self) -> str:
        return f"{self.program} {quote(self.title, MAX_TITLE)}"


def in_order(found: list[tuple[Box, Box, bool]]) -> list[Display]:
    """Displays as ``(box, work area, whether it is the main one)``, numbered."""
    ordered = sorted(found, key=lambda d: (not d[2], d[0][0], d[0][1]))
    return [Display(n, box, work) for n, (box, work, _) in enumerate(ordered, 1)]


def _shared(a: Box, b: Box) -> int:
    """The area two boxes have in common."""
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(0, wide) * max(0, high)


def _place(display: Display, main: Display) -> str:
    """Where a display is, seen from the main one."""
    if display.box[0] >= main.box[2]:
        return "to the right of the main display"
    if display.box[2] <= main.box[0]:
        return "to the left of the main display"
    if display.box[3] <= main.box[1]:
        return "above the main display"
    if display.box[1] >= main.box[3]:
        return "below the main display"
    return "next to the main display"


def _named(display: Display, found: list[Display]) -> str:
    where = "the main display" if display.number == 1 else _place(display, found[0])
    return f"display {display.number}, {where}, {display.width}x{display.height} px"


def layout(found: list[Display]) -> str:
    """How many displays there are and where they are."""
    if len(found) == 1:
        only = found[0]
        return f"Only one display is connected, {only.width}x{only.height} px."
    return f"{len(found)} displays are connected: {'; '.join(_named(d, found) for d in found)}."


def in_front(found: list[Display], windows: list[Open]) -> dict[int, list[Open]]:
    """The windows in sight on each display, by its number. A window belongs to the display
    that shows most of it."""
    seen: dict[int, list[Open]] = {d.number: [] for d in found}
    covered: set[int] = set()
    for window in windows:
        box = window.box
        on = max(found, key=lambda d: _shared(d.box, box), default=None)
        if window.minimized or on is None or not _shared(on.box, box) or on.number in covered:
            continue
        seen[on.number].append(window)
        area = (on.work[2] - on.work[0]) * (on.work[3] - on.work[1])
        if _shared(on.work, box) >= _COVERS * area:
            covered.add(on.number)
    return seen


def _rest_said(windows: list[Open], seen: dict[int, list[Open]]) -> list[str]:
    """What no picture shows: the windows behind others or minimized, and the tabs of every
    browser window."""
    in_sight = [w for there in seen.values() for w in there]
    rest = [w for w in windows if w not in in_sight]
    out = []
    if rest:
        named = "; ".join(
            w.said() + (" (minimized)" if w.minimized else "") for w in rest[:MAX_REST]
        )
        more = len(rest) - MAX_REST
        out.append(f"Open but not in sight: {named}{f'; and {more} more' if more > 0 else ''}.")
    browsers = [w for w in windows if w.browser]
    tabs = browser_tabs.lines([w.handle for w in browsers])
    return out + [f"{w.said()} has {t}." for w, t in zip(browsers, tabs, strict=True) if t]


def _windows_said(windows: list[Open]) -> str:
    if not windows:
        return "No window is open there."
    named = "; ".join(w.said() for w in windows[:MAX_WINDOWS])
    more = len(windows) - MAX_WINDOWS
    return f"In front: {named}{f'; and {more} more' if more > 0 else ''}."


def png(pixels: bytes, width: int, height: int) -> bytes:
    """Rows of blue, green, red and an unused byte, the top one first, as a PNG."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
    row = width * 3
    lines = b"".join(b"\0" + rgb[i : i + row] for i in range(0, len(rgb), row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(lines, 6))
        + chunk(b"IEND", b"")
    )


def fitted(display: Display, side: int) -> tuple[int, int]:
    """The size of a display's picture whose longer side is at most ``side`` pixels."""
    share = min(1.0, side / max(display.width, display.height))
    return max(1, round(display.width * share)), max(1, round(display.height * share))


def look_at_all(
    run: Callable[[dict[str, Any]], str], max_side: int
) -> Callable[[dict[str, Any]], str]:
    """The driver's ``get_desktop_state`` for every display, in the driver's own form. With one
    display the picture is still the driver's."""

    def look(args: dict[str, Any]) -> str:
        args = dict(args)
        wanted = args.pop("display", None)
        found = connected()
        if found and wanted is not None and wanted not in [d.number for d in found]:
            raise ToolFailed(f"There is no display {wanted}. {layout(found)}", kind="INVALID_ARGS")
        if len(found) < 2:
            raw = json.loads(run(args))
            if found:
                windows = open_windows()
                seen = in_front(found, windows)
                lines = [
                    str(raw.get("text") or ""),
                    f"{layout(found)} {_windows_said(seen[1])}",
                    *_rest_said(windows, seen),
                ]
                raw["text"] = "\n".join(filter(None, lines))
            return json.dumps(raw)
        side = int(args.get("max_image_dimension") or max_side)
        picked = [d for d in found if wanted in (None, d.number)]
        windows = open_windows()
        seen = in_front(found, windows)
        said, images, refused = [], [], []
        for display in picked[:MAX_SHOWN]:
            width, height = fitted(display, side)
            pixels = capture(display, width, height)
            if pixels is None:
                refused.append(display)
                continue
            data = base64.b64encode(png(pixels, width, height)).decode("ascii")
            images.append({"mime": "image/png", "data": data})
            blank = " The picture is one plain colour." if _plain(pixels) else ""
            there = _windows_said(seen[display.number])
            said.append(f"Picture {len(images)}: {_named(display, found)}. {there}{blank}")
        if not images:
            raise ToolFailed(
                "Windows did not let SPA take a picture of the screen. It may be locked, or an "
                "administrator prompt may be open.",
                kind="PERMISSION_OR_LOCKED",
            )
        for display in refused:
            said.append(f"Not shown: {_named(display, found)}. Windows gave no picture of it.")
        for display in picked[MAX_SHOWN:]:
            said.append(
                f"Not shown: {_named(display, found)}. To see it, ask again with "
                f"display: {display.number}."
            )
        if wanted is not None:
            said.append(layout(found))
        said += _rest_said(windows, seen)
        return json.dumps({"text": "\n".join(said), "images": images})

    return look


def in_words() -> str:
    """What is open on every display, for a model that cannot see pictures. "" where SPA cannot
    tell."""
    found = connected()
    if not found:
        return ""
    windows = open_windows()
    seen = in_front(found, windows)
    return "\n".join([
        "This model cannot see images, so it does not know what the screen looks like. Tell the "
        "user that, then what is open. A model that can see is set up in Settings > Model. "
        "computer__get_window_state reads the text of one window.",
        layout(found),
        *(f"Display {d.number}: {_windows_said(seen[d.number])}" for d in found),
        *_rest_said(windows, seen),
    ])  # fmt: skip


def sizes_of_all(run: Callable[[dict[str, Any]], str]) -> Callable[[dict[str, Any]], str]:
    """The driver's ``get_screen_size``, which knows the main display only, with the others."""

    def sizes(args: dict[str, Any]) -> str:
        raw = json.loads(run(args))
        found = connected()
        if found:
            raw["text"] = f"{raw.get('text') or ''}\n{layout(found)}".strip()
        return json.dumps(raw)

    return sizes


def _plain(pixels: bytes) -> bool:
    return pixels == pixels[:4] * (len(pixels) // 4)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32")
    _gdi32 = ctypes.WinDLL("gdi32")
    _dwmapi = ctypes.WinDLL("dwmapi")

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _BitmapHeader(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )  # fmt: skip
    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.c_void_p, _MONITORENUMPROC, wintypes.LPARAM,
    ]  # fmt: skip
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    _gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    _gdi32.StretchBlt.argtypes = [
        wintypes.HDC, *[ctypes.c_int] * 4, wintypes.HDC, *[ctypes.c_int] * 4, wintypes.DWORD,
    ]  # fmt: skip
    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
        ctypes.POINTER(_BitmapHeader), wintypes.UINT,
    ]  # fmt: skip
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    _MAIN = 1
    _HALFTONE, _SRCCOPY = 4, 0x00CC0020
    _GWL_EXSTYLE, _TOOL_WINDOW, _CLICK_THROUGH = -20, 0x80, 0x20
    _CLOAKED = 14  # on another virtual desktop, or a suspended Store app
    _DESKTOP = frozenset({"Program Manager"})  # the desktop itself is a window with this title

    def _box(r: wintypes.RECT) -> Box:
        return r.left, r.top, r.right, r.bottom

    def connected() -> list[Display]:
        """The displays connected now."""
        found: list[tuple[Box, Box, bool]] = []

        def add(monitor: int, _dc: int, _rect: Any, _data: int) -> bool:
            info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
            if _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                found.append((_box(info.rcMonitor), _box(info.rcWork), bool(info.dwFlags & _MAIN)))
            return True

        with physical_pixels():
            _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(add), 0)
        return in_order(found)

    def _in_sight(hwnd: int) -> bool:
        """Whether the user would call it a window: not a tool, an overlay or a hidden app."""
        style = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        cloaked = wintypes.DWORD(0)
        _dwmapi.DwmGetWindowAttribute(hwnd, _CLOAKED, ctypes.byref(cloaked), 4)
        return not cloaked.value and not style & (_TOOL_WINDOW | _CLICK_THROUGH)

    def open_windows() -> list[Open]:
        """The user's open windows, the front one first. SPA's own and private ones do not
        count."""
        found = []
        with physical_pixels():
            for hwnd in private_windows.visible_windows(minimized=True):
                pid, title = private_windows.window_owner_and_title(hwnd)
                exe = (private_windows.process_exe(pid) or "").rsplit("\\", 1)[-1]
                if not title.strip() or title in _DESKTOP or not _in_sight(hwnd):
                    continue
                if private_windows.private_reason(None, hwnd):
                    continue
                rect = wintypes.RECT()
                if _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    program = windows_apps.app_name(pid, exe or "a program")
                    small, web = bool(_user32.IsIconic(hwnd)), kind_of(exe) is not None
                    found.append(Open(program, title, _box(rect), hwnd, small, web))
        return found

    def capture(display: Display, width: int, height: int) -> bytes | None:
        """What a display shows now, shrunk to ``width`` by ``height``: blue, green, red and an
        unused byte for each pixel. None when Windows refuses, as on the lock screen."""
        with physical_pixels():
            screen = _user32.GetDC(None)
            if not screen:
                return None
            memory = _gdi32.CreateCompatibleDC(screen)
            bitmap = _gdi32.CreateCompatibleBitmap(screen, width, height)
            try:
                if not memory or not bitmap:
                    return None
                before = _gdi32.SelectObject(memory, bitmap)
                _gdi32.SetStretchBltMode(memory, _HALFTONE)
                _gdi32.SetBrushOrgEx(memory, 0, 0, None)
                left, top = display.box[:2]
                copied = _gdi32.StretchBlt(
                    memory, 0, 0, width, height,
                    screen, left, top, display.width, display.height, _SRCCOPY,
                )  # fmt: skip
                _gdi32.SelectObject(memory, before)  # GetDIBits needs the bitmap to be free
                if not copied:
                    return None
                head = _BitmapHeader(
                    biSize=ctypes.sizeof(_BitmapHeader),
                    biWidth=width,
                    biHeight=-height,  # the top row first
                    biPlanes=1,
                    biBitCount=32,
                )
                pixels = ctypes.create_string_buffer(width * height * 4)
                rows = _gdi32.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(head), 0)
                return pixels.raw if rows == height else None
            finally:
                if bitmap:
                    _gdi32.DeleteObject(bitmap)
                if memory:
                    _gdi32.DeleteDC(memory)
                _user32.ReleaseDC(None, screen)

else:

    def connected() -> list[Display]:
        return []

    def open_windows() -> list[Open]:
        return []

    def capture(display: Display, width: int, height: int) -> bytes | None:
        return None
