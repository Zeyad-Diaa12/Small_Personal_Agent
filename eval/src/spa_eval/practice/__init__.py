"""Independent, reset-by-construction tasks. Pass only goal and tools to the agent."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from spa_core.tools.base import Tool


@dataclass(frozen=True)
class Exercise:
    goal: str
    tools: tuple["Tool", ...]
    grade: Callable[[], bool]


def layout(seed: int) -> tuple[str, str, str]:
    """Names and positions vary independently of the requested destination."""
    names = ("Cedar", "Birch", "Maple", "Oak")
    return names[seed % 4], names[(seed + 1) % 4], names[(seed + 2) % 4]
