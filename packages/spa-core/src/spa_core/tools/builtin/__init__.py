"""The built-in tools (ADR-0011 §3): plain Python functions acting on the real machine."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.storage.memory import Memory
from spa_core.tools.base import Tool
from spa_core.tools.builtin.apps import app_tools
from spa_core.tools.builtin.archive import archive_tools
from spa_core.tools.builtin.ask import ask_tools
from spa_core.tools.builtin.clipboard import clipboard_tools
from spa_core.tools.builtin.clock import clock_tools
from spa_core.tools.builtin.files import file_tools
from spa_core.tools.builtin.memory import memory_tools
from spa_core.tools.builtin.shell import shell_tools
from spa_core.tools.builtin.system import system_tools
from spa_core.tools.builtin.watches import WatchActions, watch_tools
from spa_core.tools.builtin.web import web_tools

__all__ = ["builtin_tools"]


def builtin_tools(
    memory: Memory,
    allowed_folders: Callable[[], list[str]],
    announce: Callable[[str, dict[str, Any]], None] = lambda method, params: None,
    *,
    spa_browser: Callable[[], str | None] = lambda: None,
    watches: Callable[[], WatchActions] | None = None,
    watch_chat_context: Callable[[], tuple[bool, str]] = lambda: (False, ""),
) -> list[Tool]:
    """Every built-in tool, in the order the model sees them. ``allowed_folders`` gives the
    user's allowed folders (where files are searched and commands may run); ``announce`` sends
    an event to the companion (a memory suggestion shown in the chat); ``spa_browser`` gives the
    id of SPA's browser while browser use is on, so sites are steered there (ADR-0042 note)."""
    return [
        *clock_tools(),
        *ask_tools(),
        *file_tools(allowed_folders),
        *app_tools(spa_browser),
        *archive_tools(),
        *web_tools(spa_browser),
        *clipboard_tools(),
        *system_tools(),
        *memory_tools(memory, announce),
        *(watch_tools(watches, watch_chat_context) if watches is not None else []),
        *shell_tools(allowed_folders),
    ]
