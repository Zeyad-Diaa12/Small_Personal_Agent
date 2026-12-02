"""Built-in clock tool."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from spa_core.tools.base import Tool, object_schema, tool


def _now(a: dict[str, Any]) -> str:
    return datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M %Z")


def clock_tools() -> list[Tool]:
    return [
        tool(
            "get_time",
            "Get the current local date and time.",
            object_schema([]),
            risk="read_only",
            run=_now,
            companion_state="thinking",
        ),
    ]
