"""The user's settings and where the core keeps its files (ADR-0024 §4)."""

from spa_core.config.settings import (
    SLEEP_CORNERS,
    CompanionSettings,
    McpServerSettings,
    ModelSettings,
    Settings,
    mcp_url_problem,
)
from spa_core.config.store import (
    data_dir,
    default_settings,
    load_settings,
    replace_file,
    save_settings,
)

__all__ = [
    "SLEEP_CORNERS",
    "CompanionSettings",
    "McpServerSettings",
    "ModelSettings",
    "Settings",
    "data_dir",
    "default_settings",
    "load_settings",
    "mcp_url_problem",
    "replace_file",
    "save_settings",
]
