"""The built-in tools (ADR-0011 §3): plain Python functions acting on the real machine."""

from __future__ import annotations

from collections.abc import Callable

from spa_core.storage.memory import Memory
from spa_core.tools.base import Tool
from spa_core.tools.builtin.clock import clock_tools
from spa_core.tools.builtin.files import file_tools
from spa_core.tools.builtin.memory import memory_tools
from spa_core.tools.builtin.web import web_tools

__all__ = ["builtin_tools"]


def builtin_tools(memory: Memory, search_roots: Callable[[], list[str]]) -> list[Tool]:
    """Every built-in tool, in the order the model sees them."""
    return [*clock_tools(), *file_tools(search_roots), *web_tools(), *memory_tools(memory)]
