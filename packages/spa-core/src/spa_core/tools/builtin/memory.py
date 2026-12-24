"""Built-in memory tools (ADR-0018, ADR-0036, ADR-0044): save, look up and forget facts about
the user, set the short fields of their profile, and keep a default app or site for a task.

They carry the ``memory`` side effect: they run without a card in a chat that read only the
user's own words (the chat shows Undo), and ask first once it has read text written by others.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.shared.intents import asks_to_remember
from spa_core.storage.memory import (
    AGENT_FIELDS,
    FIELDS,
    Memory,
    MemoryRefused,
    describe_default,
)
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool


def _remember(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            note_id = memory.remember(a["text"])
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}", kind="INVALID_ARGS") from exc
        return f"Saved to memory as fact {note_id}. The user can undo it."

    return run


def _unasked_remember(
    memory: Memory, announce: Callable[[str, dict[str, Any]], None]
) -> Callable[[dict[str, Any], str], str | None]:
    """A fact the user did not ask to keep waits as a suggestion they can approve
    (ADR-0036 note): a small model saved "the site is open now" while browsing (v0.2.0)."""

    def instead(a: dict[str, Any], words: str) -> str | None:
        if asks_to_remember(words):
            return None
        text = str(a.get("text", "")).strip()
        try:
            staged = memory.suggestions.add(
                kind="memory_patch", summary=text,
                payload={"op": "add", "text": text, "category": "fact"}, tainted=False,
            )  # fmt: skip
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}", kind="INVALID_ARGS") from exc
        announce("learning.suggestion", staged)  # Keep / Discard in the chat (ADR-0047)
        return (
            "Not saved: the user did not ask to keep this. It waits as a suggestion they can "
            "keep or discard in the chat. Save facts only when the user asks."
        )

    return instead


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
            raise ToolFailed(
                f"Error: there is no fact {a['id']}; use recall to find its id.", kind="NOT_FOUND"
            )
        return f"Forgot fact {old['id']}: {old['text']}. The user can undo it."

    return run


def _set_profile(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            value = memory.set_profile(a["field"], a.get("value", ""), by_agent=True)
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}", kind="INVALID_ARGS") from exc
        label = FIELDS[a["field"]].label
        return f"{label} is now {value!r}." if value else f"{label} is now empty."

    return run


def _set_default_app(memory: Memory) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        try:
            entry = memory.set_default(
                str(a.get("task", "")), app=str(a.get("app") or ""), url=str(a.get("url") or ""),
                browser=str(a.get("browser") or ""), by_agent=True,
            )  # fmt: skip
        except MemoryRefused as exc:
            raise ToolFailed(f"Error: {exc}", kind="INVALID_ARGS") from exc
        return f"Saved default: {describe_default(entry)}. The user can undo it."

    return run


def memory_tools(
    memory: Memory,
    announce: Callable[[str, dict[str, Any]], None] = lambda method, params: None,
) -> list[Tool]:
    return [
        tool(
            "remember",
            "Save a fact the user wants kept about themselves. Never passwords or keys.",
            object_schema(["text"], text=text_param("One short sentence.")),
            risk="reversible",
            run=_remember(memory),
            unasked=_unasked_remember(memory, announce),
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
        tool(
            "set_default_app",
            "Keep the app or website the user wants for a kind of task, after they said yes "
            "to keeping it: a task name with either app (a desktop app's name) or url (a "
            "website), plus browser if they named one.",
            object_schema(
                ["task"],
                task=text_param("The kind of task, in the user's words."),
                app=text_param("A desktop app's name, as launch_app takes it."),
                url=text_param("Or a website's http(s) address."),
                browser=text_param("For a website: the browser the user named, if any."),
            ),
            risk="reversible",
            run=_set_default_app(memory),
            side_effects=("memory",),
            companion_state="thinking",
        ),
    ]
