"""Permissions the user granted for the running task or for good (ADR-0012 §2)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Grants:
    """Grants the user gave. ``always`` is saved in settings; ``task`` lasts one task."""

    always: set[str] = field(default_factory=set)
    task: set[str] = field(default_factory=set)

    def covers(self, tool: str) -> bool:
        return tool in self.always or tool in self.task
