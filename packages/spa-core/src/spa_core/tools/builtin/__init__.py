"""The built-in tools (ADR-0011 §3): plain Python functions acting on the real machine."""

from __future__ import annotations

from collections.abc import Callable

from spa_core.storage.memory import Memory
from spa_core.tools.base import Tool
from spa_core.tools.builtin.apps import app_tools
from spa_core.tools.builtin.archive import archive_tools
from spa_core.tools.builtin.clipboard import clipboard_tools
from spa_core.tools.builtin.clock import clock_tools
from spa_core.tools.builtin.files import file_tools
from spa_core.tools.builtin.memory import memory_tools
from spa_core.tools.builtin.shell import shell_tools
from spa_core.tools.builtin.system import system_tools
from spa_core.tools.builtin.web import web_tools

__all__ = ["builtin_tools"]


def builtin_tools(memory: Memory, allowed_folders: Callable[[], list[str]]) -> list[Tool]:
    """Every built-in tool, in the order the model sees them. ``allowed_folders`` gives the
    user's allowed folders (where files are searched and commands may run)."""
    return [
        *clock_tools(),
        *file_tools(allowed_folders),
        *app_tools(),
        *archive_tools(),
        *web_tools(),
        *clipboard_tools(),
        *system_tools(),
        *memory_tools(memory),
        *shell_tools(allowed_folders),
    ]
