"""Built-in memory tools (ADR-0018, ADR-0036): save, look up and forget facts about the user,
and set the short fields of their profile.

They carry the ``memory`` side effect: they run without a card in a chat that read only the
user's own words (the chat shows Undo), and ask first once it has read text written by others.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.storage.memory import AGENT_FIELDS, FIELDS, Memory, MemoryRefused
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool


def _remember(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            note_id = memory.remember(a["text"])
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}") from exc
        return f"Saved to memory as fact {note_id}. The user can undo it."

    return run


def _recall(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        query = str(a.get("query", ""))
        notes = memory.search(query) if query.strip() else memory.all()[:20]
        return "\n".join(f"- [{n['id']}] {n['text']}" for n in notes) or (
            "Nothing remembered about that."
        )

    return run


def _forget(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        old = memory.forget(int(a["id"]))
        if old is None:
            raise ToolFailed(f"Error: there is no fact {a['id']}; use recall to find its id.")
        return f"Forgot fact {old['id']}: {old['text']}. The user can undo it."

    return run


def _set_profile(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            value = memory.set_profile(a["field"], a.get("value", ""), by_agent=True)
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}") from exc
        label = FIELDS[a["field"]].label
        return f"{label} is now {value!r}." if value else f"{label} is now empty."

    return run


def memory_tools(memory: Memory) -> list[Tool]:
    return [
        tool(
            "remember",
            "Save a fact the user wants kept about themselves. Never passwords or keys.",
            object_schema(["text"], text=text_param("One short sentence.")),
            risk="reversible",
            run=_remember(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
        tool(
            "recall",
            "Look up saved facts about the user, with their ids.",
            object_schema([], query=text_param("What to look for.")),
            risk="read_only",
            run=_recall(memory),
            side_effects=("memory",),
            companion_state="thinking",
            private=lambda a: True,
        ),
        tool(
            "forget",
            "Delete a saved fact the user wants forgotten, by its id from recall.",
            object_schema(["id"], id={"type": "integer"}),
            risk="reversible",
            run=_forget(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
        tool(
            "set_profile",
            "Set a field of the user's profile when they tell you (preferred_name: what to "
            "call them); empty clears it.",
            object_schema(
                ["field", "value"],
                field={"type": "string", "enum": list(AGENT_FIELDS)},
                value={"type": "string"},
            ),
            risk="reversible",
            run=_set_profile(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
    ]
