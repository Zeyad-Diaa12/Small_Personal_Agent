"""Windows SPA never reads or controls (ADR-0017 §3): password managers, sign-in and
elevation prompts, and private browsing windows.

The check asks the operating system itself which program owns a process or window and what the
window's title is, so an id the model guesses is checked like any other. Windows only for now;
elsewhere nothing is known to be private and computer use is not offered (ADR-0005).
"""

from __future__ import annotations

import re
import sys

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
# SPA's own pointer (ADR-0071) is only shown, never a window to work in. Its title is set in
# companion/src-tauri/src/pointer.rs.
_POINTER_LINE = re.compile(r'^\s*-\s+spa-companion(?:\.exe)?\s+\(pid \d+\)\s+"SPA pointer"', re.I)


_STEMS = frozenset(name.removesuffix(".exe") for name in PRIVATE_APPS)
# Password manager names, matched inside longer names too ("Bitwarden - vault").
_BRANDS = ("1password", "bitwarden", "dashlane", "enpass", "keepass", "lastpass", "nordpass",
           "proton pass", "roboform")  # fmt: skip


def is_private_name(exe: str) -> bool:
    """An executable or app name of a private program (with or without ``.exe``)."""
    name = exe.strip().lower().rsplit("\\", 1)[-1]
    return name in PRIVATE_APPS or name.removesuffix(".exe") in _STEMS


def is_private_title(title: str) -> bool:
    return bool(PRIVATE_TITLES.search(title))


def is_private_target(name: str) -> bool:
    """Whether an app name or window title the model gives points at something private."""
    text = name.strip().lower()
    return is_private_name(text) or is_private_title(text) or any(b in text for b in _BRANDS)


def hide_private_lines(text: str) -> str:
    """A window or app list without the lines for private programs and windows, or SPA's own
    pointer."""
    kept = []
    for line in text.splitlines():
        if _POINTER_LINE.match(line):
            continue
        m = _LIST_LINE.match(line)
        if m and (is_private_name(m["exe"]) or is_private_title(line)):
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

    def visible_windows() -> list[int]:
        """Handles of the visible, not minimized top-level windows."""
        found: list[int] = []

        def add(hwnd: int, _: int) -> bool:
            if _user32.IsWindowVisible(hwnd) and not _user32.IsIconic(hwnd):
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

else:

    def visible_windows() -> list[int]:
        return []

    def process_exe(pid: int) -> str | None:
        return None

    def window_owner_and_title(hwnd: int) -> tuple[int, str]:
        return 0, ""


def private_reason(pid: int | None, window_id: int | None) -> str | None:
    """Why this process or window is off-limits, or None if it is not."""
    pids = {pid} if pid else set()
    if window_id:
        owner, title = window_owner_and_title(int(window_id))
        if is_private_title(title):
            return "it is a private browsing window"
        if owner:
            pids.add(owner)
    for p in pids:
        exe = process_exe(int(p))
        if exe and is_private_name(exe):
            return "it belongs to a password manager or a sign-in prompt"
    return None


def private_on_screen() -> str | None:
    """Why a full-screen capture would show something private, or None."""
    for hwnd in visible_windows():
        reason = private_reason(None, hwnd)
        if reason:
            return f"a private window is on screen ({reason})"
    return None
