"""Pure path normalization and containment helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path


def file_version(info: os.stat_result) -> str:
    """Compare a selected file across reads without exposing its contents."""
    if not stat.S_ISREG(info.st_mode) or not info.st_ino:
        raise ValueError("The file cannot be identified safely.")
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def is_inside(path: Path, folder: Path) -> bool:
    """Whether ``path`` resolves inside ``folder``."""
    try:
        path.resolve(strict=False).relative_to(folder.resolve(strict=False))
    except ValueError:
        return False
    return True


def normalize(value: str) -> Path:
    """Expand ``~`` in a path string without touching the filesystem."""
    return Path(value).expanduser()


def plain_local_path(path: Path) -> bool:
    """Reject redirected paths, including junctions and dangling links in any component."""
    if not path.is_absolute() or ".." in path.parts or str(path).startswith(("\\\\", "//")):
        return False
    if path.drive and any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:]):
        return False
    try:
        for part in (*reversed(path.parents), path):
            try:
                info = part.lstat()
            except FileNotFoundError:
                break  # a new path may have missing components
            attributes = getattr(info, "st_file_attributes", 0) or 0
            if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
        return path.resolve() == path
    except (OSError, RuntimeError, ValueError):
        return False
