"""Paths that hold keys or credentials, which no tool reads or writes (ADR-0012 §3, ADR-0073).

Here so that the policy can deny them and the file tools can leave them out of what they list.
"""

from __future__ import annotations

import os
from pathlib import Path

SECRET_NAMES = (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "id_rsa", "id_ecdsa", "id_ed25519",
    ".netrc", ".git-credentials", ".pgpass", ".vault-token", "gh",  # gh: ~/.config/gh
)  # fmt: skip
SECRET_SUFFIXES = (".kdbx",)  # password vaults
# Matched by whole path parts, wherever they are. Browser profiles hold cookies and saved
# passwords; the rest are the logins that Windows, command line tools and apps keep.
SECRET_SUBPATHS = (
    ("google", "chrome", "user data"), ("google", "chrome beta", "user data"),
    ("google", "chrome dev", "user data"), ("google", "chrome sxs", "user data"),
    ("microsoft", "edge", "user data"), ("microsoft", "edge beta", "user data"),
    ("microsoft", "edge dev", "user data"), ("microsoft", "edge sxs", "user data"),
    ("chromium", "user data"), ("mozilla", "firefox", "profiles"), ("bravesoftware",),
    ("opera software",), ("vivaldi", "user data"),
    ("microsoft", "credentials"), ("microsoft", "protect"),
    ("github cli", "hosts.yml"), ("gcloud", "credentials.db"),
    (".terraform.d", "credentials.tfrc.json"), ("rclone", "rclone.conf"),
    (".cache", "huggingface", "token"), (".claude", ".credentials.json"), (".codex", "auth.json"),
    ("code", "user", "globalstorage", "state.vscdb"),
    ("code", "user", "globalstorage", "state.vscdb.backup"), ("discord", "local storage"),
)  # fmt: skip
# Secrets only in the user's home folder: a project's file of the same name is ordinary.
SECRET_HOME_FILES = (
    (".m2", "settings.xml"), (".m2", "settings-security.xml"),
    (".cargo", "credentials.toml"), (".cargo", "credentials"),
)  # fmt: skip


def is_folder(path: Path) -> bool:
    """``os.path.isdir``: False, not an error, for a path the user may not look into."""
    return os.path.isdir(path)  # noqa: PTH112 - Path.is_dir raises PermissionError


def path_parts(path: Path) -> list[str]:
    """Casefolded parts as Windows opens them: trailing dots and spaces, and a stream name
    (``id_rsa::$DATA``), still name the same file."""
    parts = list(path.parts)
    if path.drive:
        parts[1:] = [part.split(":", 1)[0] for part in parts[1:]]
    return [part.casefold().rstrip(" .") for part in parts]


def _refused(parts: list[str]) -> bool:
    if any(part in SECRET_NAMES for part in parts if part != "gh") or (
        "gh" in parts and ".config" in parts
    ):
        return True
    if any(part.endswith(SECRET_SUFFIXES) for part in parts):
        return True
    for sub in SECRET_SUBPATHS:
        if any(tuple(parts[i : i + len(sub)]) == sub for i in range(len(parts))):
            return True
    return any(
        tuple(parts[-len(sub) :]) == sub
        and parts[: -len(sub)] in (path_parts(Path.home()), path_parts(Path.home().resolve()))
        for sub in SECRET_HOME_FILES
    )


def is_secret(path: Path, *, resolve: bool = True) -> bool:
    """Checks the path as written and where it leads, so ``..``, links and ``.ssh.`` spellings
    cannot slip past. ``resolve=False`` is for an entry listed from a resolved folder that is
    not a link: it already is where it leads."""
    spellings = (path, path.resolve(strict=False)) if resolve else (path,)
    return any(_refused(path_parts(p)) for p in spellings)
