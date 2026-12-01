"""How the agent reports what it does: every event goes to the companion and nowhere else.

Event names and fields are the companion protocol (ADR-0013 §3, ``spa.events/1``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Emit = Callable[[str, dict[str, Any]], None]
"""Sends one event: ``emit("tool.started", {...})``."""
