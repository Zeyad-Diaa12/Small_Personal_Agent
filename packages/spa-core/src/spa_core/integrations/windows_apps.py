"""Windows app catalog (Shell AppsFolder COM) and running-window focus (ADR-0063).

Reads packaged (MSIX / Microsoft Store) apps directly through Windows Shell COM interfaces
using ``ctypes`` — no new dependencies, no PowerShell, no shell strings, and no dependency on
``cua-driver``. Off Windows, every lookup returns empty and focusing returns False.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

from spa_core.integrations import code_hosts, private_windows

# Strict grammar for a packaged AppUserModelID: "<PackageFamilyName>!<AppId>".
# Rejects spaces, quotes, slashes, shell metacharacters, path traversal and control characters.
_AUMID_RE = re.compile(r"^[A-Za-z0-9._-]+![A-Za-z0-9._$+-]+$")
_SPLIT_PARTS = re.compile(r"[._!\\/\s-]+")
_WORD_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class AppEntry:
    """One launchable app in the Windows catalog."""

    name: str
    kind: str  # "shortcut" | "packaged"
    target: str  # .lnk path for "shortcut", validated AUMID for "packaged"


@dataclass(frozen=True)
class RunningWindow:
    """One visible, uncloaked top-level window on the desktop."""

    hwnd: int
    pid: int
    title: str
    exe_stem: str = ""
    aumid: str = ""


def valid_aumid(aumid: str) -> bool:
    """Whether ``aumid`` is a syntactically safe packaged AppUserModelID."""
    return bool(_AUMID_RE.fullmatch(aumid)) and ".." not in aumid


def is_blocked_app(name: str, target: str = "") -> bool:
    """Whether an app display name or target/AUMID points to a shell or interpreter."""
    clean = name.strip()
    if clean and (code_hosts.is_interpreter(clean) or clean.lower().endswith(" prompt")):
        return True
    if target:
        if code_hosts.is_interpreter(target) or target.lower().endswith(" prompt"):
            return True
        for part in _SPLIT_PARTS.split(target):
            if part and code_hosts.is_interpreter(part):
                return True
    return False


def _norm_words(text: str) -> list[str]:
    return _WORD_RE.findall(text.casefold())


def match_running_window(
    entry_name: str, entry_target: str, windows: list[RunningWindow]
) -> RunningWindow | None:
    """Find a currently open window that belongs to ``(entry_name, entry_target)``."""
    is_packaged = "!" in entry_target
    target_cf = entry_target.casefold()
    name_cf = entry_name.strip().casefold()
    name_words = _norm_words(entry_name)
    # 1. Exact AUMID match (authoritative for packaged apps, including ApplicationFrameHost).
    if is_packaged:
        for win in windows:
            if win.aumid and win.aumid.casefold() == target_cf:
                return win
    # 2. Match by executable stem (skip windows owned by a different packaged AUMID).
    stem_candidates = {name_cf.replace(" ", "")}
    if not is_packaged and entry_target:
        base = entry_target.replace("/", "\\").rsplit("\\", 1)[-1].casefold()
        stem_candidates.add(base.removesuffix(".lnk").removesuffix(".exe").replace(" ", ""))
    for win in windows:
        if is_packaged and win.aumid and win.aumid.casefold() != target_cf:
            continue
        if win.exe_stem and win.exe_stem.casefold() in stem_candidates:
            return win
    # 3. Match by window title (whole words of entry_name, avoiding cross-AUMID collisions).
    if not name_words:
        return None
    for win in windows:
        if is_packaged and win.aumid and win.aumid.casefold() != target_cf:
            continue
        title_cf = win.title.casefold()
        if title_cf == name_cf:
            return win
        title_words = _norm_words(win.title)
        if len(name_words) == 1:
            if name_words[0] in title_words:
                return win
        elif all(w in title_words for w in name_words):
            return win
    return None


if sys.platform == "win32":
    import ctypes
    import uuid
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, text: str) -> _GUID:
            u = uuid.UUID(text)
            d4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
            return cls(u.time_low, u.time_mid, u.time_hi_version, d4)

    class _PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]

    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
            ("wReserved2", wintypes.WORD),
            ("wReserved3", wintypes.WORD),
            ("val", ctypes.c_void_p),
            ("pad", ctypes.c_void_p),
        ]

    _FOLDERID_APPS = _GUID.from_str("{1E87508D-89C2-42F0-8A7E-645A0F50CA58}")
    _IID_ISHELLITEM = _GUID.from_str("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
    _BHID_ENUMITEMS = _GUID.from_str("{94F60519-2850-4924-AA5A-D15E84868039}")
    _IID_IENUMSHELLITEMS = _GUID.from_str("{70629033-E363-4A28-A567-0DB78006E6D7}")
    _IID_IPROPERTYSTORE = _GUID.from_str("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
    # System.AppUserModel.ID: {9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}, pid 5
    _PKEY_AUMID = _PROPERTYKEY(_GUID.from_str("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)

    _COINIT_APARTMENTTHREADED = 0x2
    _RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
    _SIGDN_NORMALDISPLAY = 0x00000000
    _SIGDN_PARENTRELATIVEPARSING = 0x80018001
    _VT_LPWSTR = 31
    _DWMWA_CLOAKED = 14
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _SW_RESTORE = 9

    _ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _version = ctypes.WinDLL("version", use_last_error=True)
    _version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p]
    _version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    _version.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    ]  # fmt: skip
    _version.VerQueryValueW.argtypes = [
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.UINT),
    ]  # fmt: skip

    _ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    _ole32.CoInitializeEx.restype = ctypes.c_long
    _ole32.CoUninitialize.argtypes = []
    _ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    _ole32.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]
    _ole32.PropVariantClear.restype = ctypes.c_long

    _shell32.SHGetKnownFolderItem.argtypes = [
        ctypes.POINTER(_GUID),
        wintypes.DWORD,
        wintypes.HANDLE,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _shell32.SHGetKnownFolderItem.restype = ctypes.c_long
    _shell32.SHGetPropertyStoreForWindow.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long

    _ENUM_CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_ENUM_CB, wintypes.LPARAM]
    _user32.EnumChildWindows.argtypes = [wintypes.HWND, _ENUM_CB, wintypes.LPARAM]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.GetApplicationUserModelId.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.UINT),
        wintypes.LPWSTR,
    ]
    _kernel32.GetApplicationUserModelId.restype = wintypes.LONG

    def _vcall(ptr: ctypes.c_void_p, index: int, restype: object, *argtypes: object):
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])  # type: ignore[arg-type]

    def _release(ptr: ctypes.c_void_p) -> None:
        if ptr and ptr.value:
            _vcall(ptr, 2, wintypes.ULONG)(ptr)

    def packaged_apps() -> list[AppEntry]:
        """Enumerate packaged (MSIX / Store) apps from Shell ``AppsFolder`` via COM."""
        hr_init = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        uninit = hr_init >= 0
        if hr_init < 0 and hr_init != _RPC_E_CHANGED_MODE:
            return []
        folder = ctypes.c_void_p()
        enum = ctypes.c_void_p()
        found: list[AppEntry] = []
        try:
            hr = _shell32.SHGetKnownFolderItem(
                ctypes.byref(_FOLDERID_APPS),
                0,
                None,
                ctypes.byref(_IID_ISHELLITEM),
                ctypes.byref(folder),
            )
            if hr < 0 or not folder.value:
                return []
            bind = _vcall(
                folder,
                3,
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = bind(
                folder,
                None,
                ctypes.byref(_BHID_ENUMITEMS),
                ctypes.byref(_IID_IENUMSHELLITEMS),
                ctypes.byref(enum),
            )
            if hr < 0 or not enum.value:
                return []
            next_fn = _vcall(
                enum,
                3,
                ctypes.c_long,
                wintypes.ULONG,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(wintypes.ULONG),
            )
            while True:
                item = ctypes.c_void_p()
                fetched = wintypes.ULONG(0)
                if next_fn(enum, 1, ctypes.byref(item), ctypes.byref(fetched)) != 0:
                    break
                if fetched.value == 0 or not item.value:
                    break
                p_name, p_parse = ctypes.c_void_p(), ctypes.c_void_p()
                try:
                    get_dn = _vcall(
                        item, 5, ctypes.c_long, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)
                    )
                    ok_name = get_dn(item, _SIGDN_NORMALDISPLAY, ctypes.byref(p_name)) == 0
                    ok_parse = (
                        get_dn(item, _SIGDN_PARENTRELATIVEPARSING, ctypes.byref(p_parse)) == 0
                    )
                    if ok_name and ok_parse and p_name.value and p_parse.value:
                        name = ctypes.wstring_at(p_name.value).strip()
                        parse = ctypes.wstring_at(p_parse.value).strip()
                        if name and valid_aumid(parse):
                            found.append(AppEntry(name=name, kind="packaged", target=parse))
                finally:
                    if p_name.value:
                        _ole32.CoTaskMemFree(p_name)
                    if p_parse.value:
                        _ole32.CoTaskMemFree(p_parse)
                    _release(item)
            return found
        finally:
            _release(enum)
            _release(folder)
            if uninit:
                _ole32.CoUninitialize()

    def _is_cloaked(hwnd: int) -> bool:
        cloaked = wintypes.DWORD(0)
        hr = _dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and cloaked.value != 0

    def _process_exe_and_aumid(pid: int) -> tuple[str, str]:
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return "", ""
        try:
            exe_stem = ""
            size = wintypes.DWORD(512)
            buf = ctypes.create_unicode_buffer(512)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                base = buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
                exe_stem = base.removesuffix(".exe")
            aumid = ""
            a_len = wintypes.UINT(260)
            a_buf = ctypes.create_unicode_buffer(260)
            if _kernel32.GetApplicationUserModelId(handle, ctypes.byref(a_len), a_buf) == 0:
                aumid = a_buf.value.strip()
            return exe_stem, aumid
        finally:
            _kernel32.CloseHandle(handle)

    def _window_property_aumid(hwnd: int) -> str:
        store = ctypes.c_void_p()
        hr = _shell32.SHGetPropertyStoreForWindow(
            hwnd, ctypes.byref(_IID_IPROPERTYSTORE), ctypes.byref(store)
        )
        if hr < 0 or not store.value:
            return ""
        pv = _PROPVARIANT()
        try:
            get_val = _vcall(
                store, 5, ctypes.c_long, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)
            )
            if (
                get_val(store, ctypes.byref(_PKEY_AUMID), ctypes.byref(pv)) == 0
                and pv.vt == _VT_LPWSTR
                and pv.val
            ):
                return ctypes.wstring_at(pv.val).strip()
            return ""
        finally:
            _ole32.PropVariantClear(ctypes.byref(pv))
            _release(store)

    def _hosted_uwp_aumid(hwnd: int, host_pid: int) -> str:
        """For an ApplicationFrameHost window, read the AUMID of its hosted CoreWindow child."""
        found = ""

        def child_cb(child: int, _lparam: int) -> bool:
            nonlocal found
            cpid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(child, ctypes.byref(cpid))
            if cpid.value and cpid.value != host_pid:
                _, aumid = _process_exe_and_aumid(cpid.value)
                if aumid:
                    found = aumid
                    return False
            return True

        _user32.EnumChildWindows(hwnd, _ENUM_CB(child_cb), 0)
        return found

    def running_windows() -> list[RunningWindow]:
        """Visible, uncloaked top-level windows with titles, exe stems, and AUMIDs."""
        hr_init = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        uninit = hr_init >= 0
        out: list[RunningWindow] = []
        try:

            def add(hwnd: int, _: int) -> bool:
                if not _user32.IsWindowVisible(hwnd) or _is_cloaked(hwnd):
                    return True
                tbuf = ctypes.create_unicode_buffer(512)
                _user32.InternalGetWindowText(hwnd, tbuf, 512)
                title = " ".join(tbuf.value.split())
                if not title:
                    return True
                pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                exe_stem, aumid = _process_exe_and_aumid(pid.value)
                if not aumid:
                    aumid = _window_property_aumid(hwnd)
                if not aumid and exe_stem == "applicationframehost":
                    aumid = _hosted_uwp_aumid(hwnd, pid.value)
                out.append(RunningWindow(int(hwnd), int(pid.value), title, exe_stem, aumid))
                return True

            _user32.EnumWindows(_ENUM_CB(add), 0)
            return out
        finally:
            if uninit:
                _ole32.CoUninitialize()

    def _file_description(path: str) -> str:
        """What a program calls itself in its version details ("" when it does not say)."""
        size = _version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        if not _version.GetFileVersionInfoW(path, 0, size, data):
            return ""
        found, length = ctypes.c_void_p(), wintypes.UINT(0)
        at = (ctypes.byref(found), ctypes.byref(length))
        if not _version.VerQueryValueW(data, "\\VarFileInfo\\Translation", *at):
            return ""
        if length.value < 4 or not found.value:
            return ""
        lang = ctypes.cast(found, ctypes.POINTER(wintypes.WORD))
        key = f"\\StringFileInfo\\{lang[0]:04x}{lang[1]:04x}\\FileDescription"
        if not _version.VerQueryValueW(data, key, *at) or not found.value:
            return ""
        return " ".join(ctypes.wstring_at(found.value).split())[:60]

    def app_name(pid: int | None, fallback: str) -> str:
        """The name to show the user for the program behind ``pid``, else ``fallback``."""
        path = private_windows.process_exe(pid) if pid else None
        return (_file_description(path) if path else "") or fallback

    def focus_window(hwnd: int) -> bool:
        """Bring ``hwnd`` to the front; returns False if Windows' foreground lock refuses."""
        if not _user32.IsWindow(hwnd):
            return False
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, _SW_RESTORE)
        ok = bool(_user32.SetForegroundWindow(hwnd))
        return ok and int(_user32.GetForegroundWindow() or 0) == int(hwnd)

else:

    def packaged_apps() -> list[AppEntry]:
        return []

    def running_windows() -> list[RunningWindow]:
        return []

    def app_name(pid: int | None, fallback: str) -> str:
        return fallback

    def focus_window(hwnd: int) -> bool:
        return False
