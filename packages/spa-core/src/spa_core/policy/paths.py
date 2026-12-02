"""Folders and files the agent never touches: system folders and secrets (ADR-0012 §3)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from spa_core.config.store import data_dir


def off_limits_folders() -> list[Path]:
    """System folders and other users' data, always off-limits for changes (§3)."""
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
    paths = [Path(r) for r in roots]
    # SPA's own settings, chats, memory and audit log: no tool may change them, so nothing
    # the model reads can grant itself permissions or erase its trail (ADR-0027).
    paths.append(data_dir())
    users = Path.home().parent
    paths += (
        [p for p in users.iterdir() if p.is_dir() and p != Path.home()] if users.is_dir() else []
    )
    return paths


SECRET_NAMES = (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "id_rsa", "id_ed25519", ".netrc",
    ".git-credentials", ".pgpass", "gh",  # gh: ~/.config/gh
)  # fmt: skip


# Browser profiles hold cookies and saved passwords.
SECRET_SUBPATHS = (
    ("google", "chrome", "user data"), ("microsoft", "edge", "user data"),
    ("mozilla", "firefox", "profiles"), ("bravesoftware",),
)  # fmt: skip


def is_secret(path: Path) -> bool:
    """Checks the canonical path, so ``..``, links and ``.ssh.`` spellings cannot slip past."""
    for p in (path, path.resolve(strict=False)):
        parts = [part.casefold().rstrip(" .") for part in p.parts]
        if any(part in SECRET_NAMES for part in parts if part != "gh") or (
            "gh" in parts and ".config" in parts
        ):
            return True
        joined = "/".join(parts)
        if any("/".join(sub) in joined for sub in SECRET_SUBPATHS):
            return True
    return False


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


def is_inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(folder.resolve(strict=False))
    except ValueError:
        return False
    return True


def normalize(value: str) -> Path:
    return Path(value).expanduser()
