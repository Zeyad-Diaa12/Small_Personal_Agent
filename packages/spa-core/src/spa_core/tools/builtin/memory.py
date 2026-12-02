"""Built-in memory tools: remember and recall short notes about the user (ADR-0018)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.storage.memory import Memory, MemoryRefused
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool


# ---- memory and time ------------------------------------------------------------------------
def _remember(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            note_id = memory.remember(a["text"])
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}") from exc
        return f"Remembered (note {note_id})."

    return run


def _recall(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        notes = memory.search(a.get("query", ""))
        return "\n".join(f"- {n['text']}" for n in notes) or "Nothing remembered about that."

    return run


def memory_tools(memory: Memory) -> list[Tool]:
    return [
        tool(
            "remember",
            "Save a short note about the user for later (never passwords or keys).",
            object_schema(["text"], text=text_param("What to remember.")),
            risk="reversible",
            run=_remember(memory),
            always_ask=True,
            side_effects=("memory",),
            companion_state="thinking",
        ),
        tool(
            "recall",
            "Look up notes saved earlier.",
            object_schema([], query=text_param("What to look for.")),
            risk="read_only",
            run=_recall(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
    ]
