"""Pure path normalization and containment helpers."""

from __future__ import annotations

from pathlib import Path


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
