"""Session-scoped and task-scoped state for the agent controller (ADR-0016, ADR-0025).

Splitting state by lifetime keeps chat switches atomic (``SessionState``) and guarantees that
per-task tracking (``TaskRun``) starts completely fresh on every ``submit()``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from spa_model import Message

from spa_core.agent.context import EARLIER
from spa_core.agent.pieces import Pieces
from spa_core.agent.report import Untracked
from spa_core.policy import addresses
from spa_core.tools.changes import Journal


class Cancelled(Exception):
    """Raised when the user cancels or stops the running task."""


class OutOfSteps(Exception):
    """The work stops early; the model answers from what it found so far.

    ``why`` is shown to the model in the final no-tools turn; ``error`` is reported as the task
    error if that last turn yields no answer.
    """

    def __init__(self, why: str, error: str = "") -> None:
        super().__init__(why)
        self.why = why
        self.error = error or f"Stopped: {why}."


def may_hold_untrusted(messages: list[Message]) -> bool:
    """Whether a history of unknown origin may hold text written by others: any tool result
    or summary of earlier turns might."""
    return any(m.role == "tool" or m.role == "system" for m in messages)


@dataclass
class StepTrace:
    """Lightweight record of one tool call for error recovery and post-task reflection."""

    tool: str
    args_preview: str
    ok: bool
    duration_ms: int = 0
    error_category: str = ""
    error_signature: str = ""
    error_preview: str = ""
    verified: bool = True
    applied_fix_id: int | None = None
    # How hard the model was asked to think for the reply that made this call (ADR-0056):
    # 0 = as usual; the trigger that raised it; the thinking tokens that reply spent.
    rung: int = 0
    effort_reason: str = ""
    think_tokens: int = 0


def _addresses_in(messages: list[Message]) -> tuple[set[str], set[str]]:
    """What a saved chat shows as really seen, and what the model made up. Seen: the user's
    messages (without the lines of folded steps, which quote calls) and what tools returned.
    Never the model's own words."""
    seen: set[str] = set()
    guessed: set[str] = set()
    put_in: dict[str | None, set[str]] = {}
    for m in messages:
        for c in m.tool_calls or ():
            put_in[c.id] = addresses.in_text(json.dumps(c.arguments, ensure_ascii=False))
        if m.role == "user":
            seen |= addresses.in_text(m.content.split(EARLIER)[0])
        elif m.role == "tool":
            guessed |= put_in.get(m.tool_call_id, set()) - seen
            seen |= addresses.in_text(m.content) - guessed
    return seen, guessed


@dataclass
class SessionState:
    """State that lives across tasks in one open chat."""

    history: list[Message] = field(default_factory=list)
    # Whether this chat read text written by others (ADR-0027) or the user's own data (ADR-0041),
    # or read text from a file on this computer (ADR-0057).
    tainted: bool = False
    private: bool = False
    read_text: bool = False
    # The user's own instructions in this chat (ADR-0041 own words).
    said: list[str] = field(default_factory=list)
    # Addresses tools returned in this chat (``said`` covers the user's own), and those the
    # model put into a call before they were seen, which no later result makes real (ADR-0055).
    addresses: set[str] = field(default_factory=set)
    guessed: set[str] = field(default_factory=set)
    # Deferred tools loaded with find_tools in load order (ADR-0029).
    loaded: dict[str, None] = field(default_factory=dict)
    # Big texts kept aside for this chat, read in pieces (ADR-0037).
    pieces: Pieces = field(default_factory=Pieces)
    # Skills used in this chat (ADR-0032), so a summary can say which to load again.
    skills_used: dict[str, None] = field(default_factory=dict)
    # Questions the model was told to ask in chat; kept across tasks for the user's reply.
    clarified: set[str] = field(default_factory=set)
    # True if the previous task ended with an undo or rejected approval (ADR-0047 signal).
    after_undo_or_reject: bool = False

    def load_history(
        self,
        messages: list[Message],
        tainted: bool | None = None,
        private: bool | None = None,
    ) -> None:
        """Replace the conversation when switching chats; unknown trust flags fail safe."""
        self.history = list(messages)
        self.tainted = may_hold_untrusted(messages) if tainted is None else tainted
        self.private = may_hold_untrusted(messages) if private is None else private
        self.read_text = False
        self.loaded = {}
        self.said = []
        self.addresses, self.guessed = _addresses_in(messages)
        self.pieces.clear()
        self.skills_used = {
            str((c.arguments or {}).get("name")): None
            for m in messages
            for c in m.tool_calls or ()
            if c.name == "use_skill"
        }
        self.after_undo_or_reject = False

    def add_note(self, text: str) -> list[Message] | None:
        """Append SPA's own note to the end of its last answer (ADR-0045 Undo task)."""
        for i in range(len(self.history) - 1, -1, -1):
            m = self.history[i]
            if m.role == "assistant" and not m.tool_calls:
                self.history[i] = Message("assistant", f"{m.content}\n\n{text}".strip())
                return list(self.history)
        return None

    def user_words(self) -> str:
        """What the user typed in this chat, excluding folded tool output and notes."""
        return "\n".join(self.said)


class TaskRun:
    """State created fresh for one submitted task and discarded when it ends."""

    def __init__(
        self,
        task_id: str,
        instruction: str,
        undo_key: str,
        *,
        deadline: float,
        record_change: Callable[[str, dict[str, Any]], None],
        chat_id: str | None = None,
        initiator: str = "user",
    ) -> None:
        self.info: dict[str, Any] = {
            "id": task_id,
            "instruction": instruction,
            "steps": 0,
            "key": undo_key,
        }
        self.journal = Journal(lambda c: record_change(undo_key, c.to_dict()))
        self.untracked = Untracked()
        self.grants: set[str] = set()
        self.rejected: set[str] = set()
        self.deadline = deadline
        self.steps: list[StepTrace] = []
        self.skills_used: list[str] = []
        self.applied_fixes: list[int] = []
        self.after_undo_or_reject: bool = False
        # False once the task did something that must not happen twice (ADR-0054).
        self.repeatable: bool = True
        self.doubted: bool = False  # the check found the task not done
        self.answer: str = ""
        self.tainted_at_end: bool = False
        self.completed: bool = False
        self.cancelled: bool = False
        self.chat_id = chat_id
        # Who started it: "user", "summon" (the hotkey, with a selection) or "watch" (ADR-0060).
        self.initiator = initiator

    @property
    def id(self) -> str:
        return str(self.info["id"])

    @property
    def key(self) -> str:
        return str(self.info["key"])
