"""Folders and files the agent never touches, or asks about: system folders, secrets and
files that often hold keys (ADR-0012 §3, ADR-0073)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from spa_core.config.store import data_dir
from spa_core.shared.paths import is_inside, normalize
from spa_core.shared.secret_paths import is_folder, is_secret, path_parts

__all__ = [
    "AUTOSTART_NAMES",
    "AUTOSTART_SUBPATHS",
    "NOT_SENSITIVE",
    "SENSITIVE_NAMES",
    "SENSITIVE_PREFIX",
    "SENSITIVE_SUFFIXES",
    "is_autostart",
    "is_broad_folder",
    "is_inside",
    "is_secret",
    "is_sensitive_file",
    "normalize",
    "off_limits_folders",
    "system_folders",
]


# Files that often hold keys beside ordinary work: reading or writing one asks each time.
SENSITIVE_NAMES = (".env", ".npmrc", ".pypirc")
SENSITIVE_PREFIX = ".env."
SENSITIVE_SUFFIXES = (".pem", ".pfx", ".p12", ".key")
NOT_SENSITIVE = (".env.example", ".env.sample")  # templates without real values


def system_folders() -> list[Path]:
    """Windows and the installed programs, or their like elsewhere."""
    if sys.platform == "win32":
        env = os.environ
        roots = [
            env.get("SystemRoot", r"C:\Windows"),
            env.get("ProgramFiles", r"C:\Program Files"),
            env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            env.get("ProgramData", r"C:\ProgramData"),
        ]
    else:
        roots = ["/bin", "/boot", "/etc", "/lib", "/sbin", "/usr", "/var", "/System", "/Library"]
    return [Path(r) for r in roots]


def off_limits_folders() -> list[Path]:
    """System folders and other users' data, always off-limits for changes (§3)."""
    paths = system_folders()
    # SPA's own settings, chats, memory and audit log: no tool may change them, so nothing
    # the model reads can grant itself permissions or erase its trail (ADR-0027).
    paths.append(data_dir())
    users = Path.home().parent
    paths += (
        [p for p in users.iterdir() if p.is_dir() and p != Path.home()] if users.is_dir() else []
    )
    return paths


def is_broad_folder(folder: Path) -> bool:
    """A folder too wide to open for a whole task (ADR-0073): a drive root, the home folder or
    one above it, and anything among the system folders."""
    real = folder.resolve(strict=False)
    return (
        real.parent == real
        or Path.home().resolve().is_relative_to(real)
        or any(is_inside(real, root) for root in system_folders())
    )


def is_sensitive_file(path: Path) -> bool:
    """A file that often holds keys (ADR-0073), judged by its own name as written and where it
    leads. A folder is not one, and a refused file is ``is_secret``'s."""
    named = any(
        name in SENSITIVE_NAMES
        or name.endswith(SENSITIVE_SUFFIXES)
        or (name.startswith(SENSITIVE_PREFIX) and name not in NOT_SENSITIVE)
        for p in (path, path.resolve(strict=False))
        for name in path_parts(p)[-1:]
    )
    return named and not is_folder(path) and not is_secret(path)


# Places whose files run on their own later: at login, when a shell starts, or on a git
# command. Writing there is as good as running code, so it asks every time (ADR-0027).
AUTOSTART_SUBPATHS = (
    ("start menu", "programs", "startup"), ("windowspowershell",), ("documents", "powershell"),
    (".config", "autostart"), ("library", "launchagents"), (".git", "hooks"),
    (".config", "fish"), (".config", "systemd"),
)  # fmt: skip
AUTOSTART_NAMES = (
    ".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc", ".zprofile", ".zshenv",
    ".zlogin", ".xprofile", ".xinitrc",
)  # fmt: skip


def is_autostart(path: Path) -> bool:
    """Whether a file written at ``path`` would run later by itself (startup, shell, hooks)."""
    for p in (path, path.resolve(strict=False)):
        parts = [part.casefold().rstrip(" .") for part in p.parts]
        if any(part in AUTOSTART_NAMES for part in parts):
            return True
        joined = "/".join(parts)
        if any("/".join(sub) in joined for sub in AUTOSTART_SUBPATHS):
            return True
    return False
