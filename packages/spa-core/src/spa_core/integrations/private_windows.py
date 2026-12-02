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


def is_private_name(exe: str) -> bool:
    return exe.strip().lower().rsplit("\\", 1)[-1] in PRIVATE_APPS


def is_private_title(title: str) -> bool:
    return bool(PRIVATE_TITLES.search(title))


def hide_private_lines(text: str) -> str:
    """A window or app list without the lines for private programs and windows."""
    kept = []
    for line in text.splitlines():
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

    def window_owner_and_title(hwnd: int) -> tuple[int, str]:
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        buf = ctypes.create_unicode_buffer(_user32.GetWindowTextLengthW(hwnd) + 1)
        _user32.GetWindowTextW(hwnd, buf, len(buf))
        return pid.value, buf.value

else:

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
