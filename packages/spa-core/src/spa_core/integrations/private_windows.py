"""Windows SPA never reads or controls (ADR-0017 §3): password managers, sign-in and
elevation prompts, private browsing windows, and SPA's own windows, where only the user
changes settings and answers cards (ADR-0073).

The check asks the operating system itself which program owns a process or window and what the
window's title is, so an id the model guesses is checked like any other. Windows only for now;
elsewhere nothing is known to be private and computer use is not offered (ADR-0005).
"""

from __future__ import annotations

import re
import sys

from spa_core.integrations import win32_uia
from spa_core.integrations.browser.installed import Kind, is_browser, kind_of

# Executable names, lower case.
PRIVATE_APPS = frozenset(
    {
        "1password.exe",
        "bitwarden.exe",
        "dashlane.exe",
        "enpass.exe",
        "keepass.exe",
        "keepassxc.exe",
        "keeper.exe",
        "lastpass.exe",
        "nordpass.exe",
        "proton pass.exe",
        "roboform.exe",
        "credentialuibroker.exe",  # Windows credential prompt
        "consent.exe",  # UAC elevation prompt
        "logonui.exe",  # sign-in screen
    }
)
PRIVATE_TITLES = re.compile(r"\b(InPrivate|Incognito|Private Browsing|Private window)\b", re.I)
_LIST_LINE = re.compile(r"^\s*-\s+(?P<exe>[^(\n]+?)\s+\(pid \d+\)")
# The companion: its program (companion/src-tauri/Cargo.toml) and what its windows are called.
_OWN_APP, _OWN_NAMES = "spa-companion", frozenset({"spa", "spa-companion"})
# The driver's own mark at the end of a line, after the title.
_LISTED_WINDOW = re.compile(r"\[window_id: (\d+)\](?: \[off-screen\])?\s*$")
PRIVATE_BROWSING = "it is a private browsing window"
OWN_WINDOW = "it is SPA's own window, which only the user controls"

_STEMS = frozenset(name.removesuffix(".exe") for name in PRIVATE_APPS)
# Password manager names, matched inside longer names too ("Bitwarden - vault").
_BRANDS = ("1password", "bitwarden", "dashlane", "enpass", "keepass", "lastpass", "nordpass",
           "proton pass", "roboform")  # fmt: skip


def is_private_name(exe: str) -> bool:
    """An executable or app name of a private program (with or without ``.exe``)."""
    name = exe.strip().lower().rsplit("\\", 1)[-1]
    return name in PRIVATE_APPS or name.removesuffix(".exe") in _STEMS


def is_own_app(exe: str) -> bool:
    """Whether an executable, with or without its folder, is SPA's companion."""
    return exe.strip().lower().rsplit("\\", 1)[-1].removesuffix(".exe") == _OWN_APP


def is_own_target(name: str) -> bool:
    """Whether an app name or window title the model gives is SPA itself."""
    return name.strip().lower().removesuffix(".exe") in _OWN_NAMES


def is_private_title(title: str) -> bool:
    return bool(PRIVATE_TITLES.search(title))


def is_private_target(name: str) -> bool:
    """Whether an app name or window title the model gives points at something private."""
    text = name.strip().lower()
    return is_private_name(text) or is_private_title(text) or any(b in text for b in _BRANDS)


# What ends the browser's own part of a name; the user's profile follows it.
_PROFILE = re.compile(r"\s[-\u2013\u2014]\s|[:,]\s")


def names_a_private_mode(title: str, inside: str, brand: str = "") -> bool:
    """Whether a browser says inside its window that it is private, as in "News - Brave
    (Private)" for a window titled "News - Brave". Chrome and Brave leave it out of the title.
    What counts is a bracket after the last mention of the browser, before a profile's name:
    Chromium's own texts have it there in all 81 languages (2026-12-25). In Russian a profile
    stands in brackets too, so SPA stays out of that window as well. ``brand``: how the browser
    is called in every language, else the end of the title is taken for it."""
    title, inside = (re.sub("[\u200b-\u200f]", "", t).strip() for t in (title, inside))
    name = brand if brand and brand in inside else title.rsplit(" - ", 1)[-1]
    if not name:
        return False
    _, named, rest = inside.rpartition(name)
    said = _PROFILE.split(rest, maxsplit=1)[0]
    return bool(named) and any(bracket in said for bracket in "(\uff08")


# What each browser window said, by window and process: it never changes while it is open, and
# asking takes about half a second.
_ASKED: dict[tuple[int, int], bool] = {}


def known_browser(window: int) -> Kind | None:
    """The browser a window belongs to, if it is one whose private windows SPA can tell. SPA
    names the tabs of these only (ADR-0081)."""
    return kind_of(process_exe(window_owner_and_title(window)[0]) or "")


def _private_browsing(window: int) -> str | None:
    """Why a browser's window is off-limits, or None if it is not."""
    pid, title = window_owner_and_title(window)
    exe = process_exe(pid) or ""
    if not title.strip() or not is_browser(exe):
        return None  # a browser's menus and lists have no title; their window is asked
    if (window, pid) not in _ASKED:
        inside = win32_uia.inner_name(window)
        brand = kind.brand if (kind := kind_of(exe)) else ""
        if inside is None or (brand in title and brand not in inside):
            return "its browser did not say whether it is a private window"
        if len(_ASKED) >= 500:
            _ASKED.clear()
        _ASKED[window, pid] = names_a_private_mode(title, inside, brand)
    return PRIVATE_BROWSING if _ASKED[window, pid] else None


def hide_private_lines(text: str) -> str:
    """A window or app list without the lines for private programs and windows, or SPA's own."""
    kept = []
    for line in text.splitlines():
        m = _LIST_LINE.match(line)
        if m and (is_private_name(m["exe"]) or is_own_app(m["exe"]) or is_private_title(line)):
            continue
        window = _LISTED_WINDOW.search(line) if m else None
        if window and _private_browsing(int(window[1])):
            continue
        kept.append(line)
    return "\n".join(kept)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND
    _GA_ROOT, _GA_ROOTOWNER = 2, 3
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]  # fmt: skip
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _QUERY_LIMITED_INFORMATION = 0x1000

    def process_exe(pid: int) -> str | None:
        handle = _kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            ok = _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            return buf.value if ok else None
        finally:
            _kernel32.CloseHandle(handle)

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]

    def visible_windows(minimized: bool = False) -> list[int]:
        """Handles of the visible top-level windows, ``minimized`` ones only if asked for."""
        found: list[int] = []

        def add(hwnd: int, _: int) -> bool:
            if _user32.IsWindowVisible(hwnd) and (minimized or not _user32.IsIconic(hwnd)):
                found.append(int(hwnd))
            return True

        _user32.EnumWindows(_WNDENUMPROC(add), 0)
        return found

    def window_owner_and_title(hwnd: int) -> tuple[int, str]:
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        buf = ctypes.create_unicode_buffer(_user32.GetWindowTextLengthW(hwnd) + 1)
        _user32.GetWindowTextW(hwnd, buf, len(buf))
        return pid.value, buf.value

    def window_family(hwnd: int) -> set[int]:
        """``hwnd``, the top-level window it is part of and the window that opened that one: a
        web view, and the lists it opens, belong to another process than the app."""
        above = (_user32.GetAncestor(hwnd, flag) for flag in (_GA_ROOT, _GA_ROOTOWNER))
        return {hwnd, *(int(h) for h in above if h)}

else:

    def visible_windows(minimized: bool = False) -> list[int]:
        return []

    def process_exe(pid: int) -> str | None:
        return None

    def window_owner_and_title(hwnd: int) -> tuple[int, str]:
        return 0, ""

    def window_family(hwnd: int) -> set[int]:
        return {hwnd}


def private_reason(pid: int | None, window_id: int | None) -> str | None:
    """Why this process or window is off-limits, or None if it is not."""
    pids = {pid} if pid else set()
    for window in window_family(int(window_id)) if window_id else ():
        owner, title = window_owner_and_title(window)
        if is_private_title(title):
            return PRIVATE_BROWSING
        if reason := _private_browsing(window):
            return reason
        if owner:
            pids.add(owner)
    for exe in filter(None, (process_exe(int(p)) for p in pids)):
        if is_private_name(exe):
            return "it belongs to a password manager or a sign-in prompt"
        if is_own_app(exe):
            return OWN_WINDOW
    return None


def private_name(name: str) -> str | None:
    """Why something the model calls by this name is off-limits, or None if it is not."""
    if is_private_target(name):
        return f"'{name}' is a password manager, a sign-in prompt or a private window"
    return None


def private_named(name: str, acts: bool = True) -> str | None:
    """Why the app or window by this name is off-limits, or None if it is not. To act in it, the
    driver takes any part of a name and picks the window itself, so a part that also fits an
    off-limits window is refused, without saying which window that is."""
    if reason := private_name(name):
        return reason
    if is_own_target(name):
        return OWN_WINDOW
    part = name.strip().lower().removesuffix(".exe") if acts else ""
    for hwnd in visible_windows(minimized=True) if part else ():
        owner, title = window_owner_and_title(hwnd)
        exe = (process_exe(owner) or "") if owner else ""
        program = exe.lower().rsplit("\\", 1)[-1].removesuffix(".exe")
        if (part in title.lower() or part in program) and private_reason(None, hwnd):
            return (
                f"'{name}' also fits a window SPA must not touch. Give the window_id from "
                "computer__list_windows instead of a name"
            )
    return None


def private_window_of(pid: int, window_id: int | None = None) -> str | None:
    """Why acting in this process is off-limits when ``window_id`` is not one of its windows, or
    None if it is not: the driver may then pick the window itself."""
    if window_id and window_owner_and_title(window_id)[0] == pid:
        return None
    for hwnd in visible_windows(minimized=True):
        if window_owner_and_title(hwnd)[0] == pid and private_reason(None, hwnd):
            return (
                "one of this program's windows is off-limits. Give the window_id from "
                "computer__list_windows too"
            )
    return None


def private_on_screen() -> str | None:
    """Why a full-screen capture would show something private, or None. SPA's own windows do not
    count: the character is nearly always there and the user asks from the chat, so they would
    stop every picture, and seeing them changes nothing."""
    for hwnd in visible_windows():
        reason = private_reason(None, hwnd)
        if reason and reason != OWN_WINDOW:
            return f"a private window is on screen ({reason})"
    return None
