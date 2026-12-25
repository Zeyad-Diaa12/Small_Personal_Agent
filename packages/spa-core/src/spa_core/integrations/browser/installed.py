"""Which browser SPA drives, and where its profile lives (ADR-0042).

SPA finds installed browsers through Windows' App Paths registration and never downloads one.
Each browser gets SPA's own profile folder, never the user's everyday profile.
"""

from __future__ import annotations

import functools
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Kind:
    id: str
    name: str  # as the user and the model see it
    program: str  # its file name in App Paths
    channel: str | None  # Playwright's channel; None: started from its program
    folder: str  # SPA's profile folder for it, in SPA's data folder

    @property
    def brand(self) -> str:
        """The word of its name that stays the same in every language."""
        return self.name.split()[-1]


KINDS = {
    k.id: k
    for k in (
        # Edge keeps the folder name ADR-0040 gave SPA's browser, with the user's sign-ins.
        Kind("edge", "Microsoft Edge", "msedge.exe", "msedge", "browser"),
        Kind("chrome", "Google Chrome", "chrome.exe", "chrome", "browser-chrome"),
        Kind("brave", "Brave", "brave.exe", None, "browser-brave"),
    )
}
AUTO = ("edge", "chrome")  # "Automatic": Edge, else Chrome (ADR-0040 §1)


@dataclass(frozen=True)
class Launch:
    """One way to start SPA's browser: which browser, SPA's profile for it, and how."""

    name: str
    profile: Path
    channel: str | None = None
    executable: Path | None = None
    program: Path | None = None  # the installed program, for a plain window to sign in


def find_program(file_name: str) -> Path | None:
    """The installed program registered under App Paths (this user's first), if it exists."""
    if sys.platform != "win32":
        return None
    import winreg

    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{file_name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as k:
                value, _ = winreg.QueryValueEx(k, "")
        except OSError:
            continue
        path = Path(str(value).strip().strip('"'))
        if path.is_file():
            return path
    return None


def kind_of(program: str) -> Kind | None:
    """Which of the browsers SPA knows a program is, by its file name."""
    name = program.rsplit("\\", 1)[-1].casefold()
    return next((k for k in KINDS.values() if k.program == name), None)


def is_browser(program: str) -> bool:
    """Whether a program, by its file name, is a web browser."""
    return program.rsplit("\\", 1)[-1].casefold() in _browsers()


@functools.cache
def _browsers() -> frozenset[str]:
    """The browsers registered with Windows, and the ones SPA can drive itself."""
    names = {k.program for k in KINDS.values()}
    if sys.platform == "win32":
        import winreg

        clients = r"SOFTWARE\Clients\StartMenuInternet"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, clients) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        command = rf"{winreg.EnumKey(key, i)}\shell\open\command"
                        try:
                            started = winreg.QueryValue(key, command)
                        except OSError:
                            continue
                        if exe := re.search(r'([^\\/"]+\.exe)\b', started, re.IGNORECASE):
                            names.add(exe[1])
            except OSError:
                continue
    return frozenset(n.casefold() for n in names)


def installed() -> list[str]:
    """The ids of the browsers SPA can use on this computer, in menu order."""
    return [k.id for k in KINDS.values() if find_program(k.program)]


def launches(choice: str, data: Path) -> list[Launch]:
    """What to try, in order, for the user's choice ("auto", "edge", "chrome" or "brave")."""
    ids = AUTO if choice not in KINDS else (choice,)
    out = []
    for kind in map(KINDS.__getitem__, ids):
        program = find_program(kind.program)
        if kind.channel is None and program is None:
            continue  # Brave starts only from its installed program
        out.append(
            Launch(
                kind.name,
                data / kind.folder,
                channel=kind.channel,
                executable=None if kind.channel else program,
                program=program,
            )
        )
    return out


def profiles(data: Path) -> list[Path]:
    """Every profile folder SPA may have made, for clearing data."""
    return [data / k.folder for k in KINDS.values()]
