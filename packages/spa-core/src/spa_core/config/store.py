"""Where the core keeps its files, and loading and saving ``config.json``."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

from spa_core.config.settings import Settings

_REPLACE_WAITS = (0.02, 0.05, 0.1, 0.2, 0.4)  # seconds between tries


def data_dir() -> Path:
    """``%LOCALAPPDATA%\\SPA`` on Windows, ``~/Library/Application Support/SPA`` on macOS,
    ``$XDG_DATA_HOME/spa`` elsewhere. ``SPA_DATA_DIR`` overrides it (tests, portable use)."""
    override = os.environ.get("SPA_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "SPA"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "SPA"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "spa"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return data_dir() / "config.json"


def load_settings() -> Settings:
    path = settings_path()
    if not path.exists():
        settings = default_settings()
        save_settings(settings)
        return settings
    try:
        return Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, TypeError, AttributeError):
        backup = path.with_name(f"config.invalid-{uuid.uuid4().hex[:8]}.json")
        path.replace(backup)
        settings = default_settings()
        save_settings(settings)
        return settings


def replace_file(new: Path, path: Path) -> None:
    """Put ``new`` where ``path`` is. Windows refuses while another program has ``path`` open, as
    a virus scanner or a backup does for a moment, so a refusal is tried again for under a
    second before it counts."""
    for wait in _REPLACE_WAITS:
        try:
            new.replace(path)
            return
        except PermissionError:
            time.sleep(wait)
    new.replace(path)


def save_settings(settings: Settings) -> None:
    path = settings_path()
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        mode="w",
        encoding="utf-8",
        suffix=".tmp",
        delete=False,
    ) as out:
        tmp = Path(out.name)
        try:
            json.dump(settings.to_dict(), out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        replace_file(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def default_settings() -> Settings:
    """First run: allow the user's Documents and Desktop, nothing else."""
    home = Path.home()
    folders = [str(home / name) for name in ("Documents", "Desktop") if (home / name).is_dir()]
    return Settings(allowed_folders=folders)
