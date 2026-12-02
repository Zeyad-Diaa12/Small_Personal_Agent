"""Where the core keeps its files, and loading and saving ``config.json``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from spa_core.config.settings import Settings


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
    return Settings.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_settings(settings: Settings) -> None:
    path = settings_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(path)


def default_settings() -> Settings:
    """First run: allow the user's Documents and Desktop, nothing else."""
    home = Path.home()
    folders = [str(home / name) for name in ("Documents", "Desktop") if (home / name).is_dir()]
    return Settings(allowed_folders=folders)
