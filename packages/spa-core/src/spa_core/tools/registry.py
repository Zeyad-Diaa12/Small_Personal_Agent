"""Every tool the agent may know: the built-in ones plus whatever MCP servers offer right now."""

from __future__ import annotations

from collections.abc import Callable

from spa_core.config import Settings
from spa_core.tools.base import Tool


class ToolRegistry:
    """Built-in and MCP tools in one list; the user's switches decide which the model sees."""

    def __init__(
        self,
        builtin: list[Tool],
        external: Callable[[], list[Tool]],
        settings: Callable[[], Settings],
    ) -> None:
        self._builtin = builtin
        self._external = external
        self._settings = settings

    def all(self) -> list[Tool]:
        """Every known tool, switched on or not (for the settings screen)."""
        return self._builtin + self._external()

    def enabled(self) -> list[Tool]:
        """The tools the model is offered: everything the user has not switched off. While
        memory is paused, SPA's memory tools are not offered (ADR-0036)."""
        s = self._settings()
        off = set(s.disabled_tools)
        paused = s.memory_paused
        return [
            t
            for t in self.all()
            if t.name not in off
            and not (paused and t.source == "builtin" and "memory" in t.side_effects)
        ]

    def by_name(self) -> dict[str, Tool]:
        return {t.name: t for t in self.all()}
