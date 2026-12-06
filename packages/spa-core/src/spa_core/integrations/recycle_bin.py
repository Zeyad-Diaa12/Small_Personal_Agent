"""The Windows Recycle Bin, so a file SPA deletes or replaces can be restored (ADR-0045).

Files go there through ``SHFileOperationW``, as Explorer's own Delete does. Each recycled file
leaves two files in the user's ``$Recycle.Bin`` folder on its drive: ``$I…`` holds the original
path and ``$R…`` the file itself. SPA keeps the ``$I`` path as the record of the deletion and
restores the file by moving the ``$R`` file back and removing the ``$I`` file.

Windows must never erase a file for good while SPA believes it can be undone: ``can_recycle``
says beforehand whether the drive has a Recycle Bin, and ``recycle`` checks afterwards that the
record is there. Other systems have no Recycle Bin here yet (ADR-0005): ``can_recycle`` is False.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import struct
import sys
import time
from pathlib import Path
from typing import Protocol

BIN_FOLDER = "$Recycle.Bin"


class RecycleFailed(OSError):
    """Windows did not move the file to the Recycle Bin, and the file is still there."""


class Bin(Protocol):
    def can_recycle(self, path: Path) -> bool:
        """Whether deleting ``path`` would put it in a Recycle Bin."""
        ...

    def recycle(self, path: Path) -> str:
        """Move the file to the Recycle Bin. Returns its record, or "" when Windows erased it
        for good after all. Raises ``RecycleFailed`` when the file is still there."""
        ...

    def holds(self, record: str) -> bool:
        """Whether the recycled file is still in the Recycle Bin."""
        ...

    def restore(self, record: str, to: Path) -> None:
        """Put the recycled file back at ``to``, which must be free."""
        ...


class NoBin:
    """A system without a Recycle Bin SPA can use: every delete is for good."""

    def can_recycle(self, path: Path) -> bool:
        return False

    def recycle(self, path: Path) -> str:
        raise RecycleFailed(f"There is no Recycle Bin for {path}.")

    def holds(self, record: str) -> bool:
        return False

    def restore(self, record: str, to: Path) -> None:
        raise FileNotFoundError(record)


def read_record(i_file: Path) -> str:
    """The original path stored in a ``$I`` file (format 1 of Windows Vista to 8, format 2 of
    Windows 10 and 11)."""
    data = i_file.read_bytes()
    (version,) = struct.unpack_from("<q", data, 0)
    if version == 2:
        (length,) = struct.unpack_from("<i", data, 24)
        return data[28 : 28 + 2 * length].decode("utf-16-le").rstrip("\0")
    return data[24 : 24 + 520].decode("utf-16-le").split("\0")[0]


def data_file(record: str) -> Path:
    """The ``$R`` file that holds the recycled file of a ``$I`` record."""
    i_file = Path(record)
    return i_file.with_name("$R" + i_file.name[2:])


def _bin_folders(root: str) -> list[Path]:
    """The Recycle Bin folders on a drive that this user can read (their own)."""
    found: list[Path] = []
    with contextlib.suppress(OSError):
        for folder in (Path(root) / BIN_FOLDER).iterdir():
            with contextlib.suppress(OSError):
                if folder.is_dir() and os.access(folder, os.R_OK):
                    found.append(folder)
    return found


if sys.platform == "win32":  # the type checker runs on Linux too (CI)

    class WindowsBin:
        """The Recycle Bin of the signed-in Windows user."""

        DRIVE_FIXED = 3
        BITBUCKET = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"

        def can_recycle(self, path: Path) -> bool:
            root = path.anchor
            if not root or root.startswith("\\\\") or BIN_FOLDER.casefold() in str(path).casefold():
                return False  # network paths and the Recycle Bin itself
            if ctypes.windll.kernel32.GetDriveTypeW(root) != self.DRIVE_FIXED:
                return False  # USB sticks, card readers and network drives erase for good
            nuke, max_mb = self._volume_settings(root)
            if nuke:
                return False  # the user turned the Recycle Bin off for this drive
            # A file bigger than the bin's size limit would be erased instead.
            return max_mb is None or not path.is_file() or path.stat().st_size <= max_mb * 1024**2

        def _volume_settings(self, root: str) -> tuple[bool, int | None]:
            """The drive's "Don't move files to the Recycle Bin" switch and its size limit (MB)."""
            import winreg

            buffer = ctypes.create_unicode_buffer(64)
            if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root, buffer, 64):
                return False, None
            guid = buffer.value.rstrip("\\").rsplit("\\", 1)[-1].removeprefix("Volume")
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{self.BITBUCKET}\\{guid}") as key:
                    values = {}
                    for name in ("NukeOnDelete", "MaxCapacity"):
                        with contextlib.suppress(OSError):
                            values[name] = int(winreg.QueryValueEx(key, name)[0])
            except OSError:
                return False, None  # never changed by the user: Windows' defaults
            return bool(values.get("NukeOnDelete")), values.get("MaxCapacity")

        def recycle(self, path: Path) -> str:
            path = path.absolute()  # not resolved: the record holds the path as the user named it
            started = time.time()
            _shell_delete(path)
            if path.exists():
                raise RecycleFailed(f"Windows did not move {path} to the Recycle Bin.")
            return self._find_record(path, started)

        @staticmethod
        def _find_record(path: Path, since: float) -> str:
            """The newest ``$I`` record of ``path`` on its drive, or "" if there is none."""
            newest: tuple[float, Path] | None = None
            for folder in _bin_folders(path.anchor):
                with contextlib.suppress(OSError):
                    for i_file in folder.glob("$I*"):
                        with contextlib.suppress(OSError):
                            made = i_file.stat().st_mtime
                            if made < since - 5:
                                continue
                            if read_record(i_file).casefold() != str(path).casefold():
                                continue
                            if newest is None or made > newest[0]:
                                newest = (made, i_file)
            return str(newest[1]) if newest else ""

        def holds(self, record: str) -> bool:
            return Path(record).is_file() and data_file(record).exists()

        def restore(self, record: str, to: Path) -> None:
            if to.exists():
                raise FileExistsError(f"{to} exists.")
            to.parent.mkdir(parents=True, exist_ok=True)
            data_file(record).rename(to)  # same drive; on Windows it fails rather than replace
            Path(record).unlink(missing_ok=True)

    def _shell_delete(path: Path) -> None:
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_uint16),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        fo_delete = 3
        # Silent and without "Are you sure?" (SPA's own card asked), but with Windows' warning if it
        # would erase the file for good after all (FOF_WANTNUKEWARNING overrides NOCONFIRMATION).
        flags = 0x0004 | 0x0010 | 0x0040 | 0x0400 | 0x4000  # SILENT NOCONFIRMATION ALLOWUNDO
        #                                                     NOERRORUI WANTNUKEWARNING
        op = SHFILEOPSTRUCTW(wFunc=fo_delete, pFrom=str(path) + "\0", fFlags=flags)
        code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if code != 0 and path.exists():
            raise RecycleFailed(f"Windows could not move {path} to the Recycle Bin (code {code}).")


def default_bin() -> Bin:
    if sys.platform == "win32":
        return WindowsBin()
    return NoBin()
