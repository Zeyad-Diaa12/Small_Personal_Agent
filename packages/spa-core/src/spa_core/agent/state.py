"""Session-scoped and task-scoped state for the agent controller (ADR-0016, ADR-0025).

Splitting state by lifetime keeps chat switches atomic (``SessionState``) and guarantees that
per-task tracking (``TaskRun``) starts completely fresh on every ``submit()``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from spa_model import Message

from spa_core.agent.context import EARLIER
from spa_core.agent.pieces import Pieces
from spa_core.agent.report import Untracked
from spa_core.agent.service_task import Pending
from spa_core.agent.skills import NOTE_START
from spa_core.policy import addresses
from spa_core.tools.builtin.skills import HELPERS
from spa_core.tools.changes import Journal


class Cancelled(Exception):
    """Raised when the user cancels or stops the running task."""


class OutOfTime(Exception):
    """Raised when the task's time is up. It ends the task and is never a tool's error."""


class OutOfSteps(Exception):
    """The work stops early; the model answers from what it found so far.

    ``why`` is shown to the model in the final no-tools turn. ``error`` is the reason for the
    user, and ``plain`` the same reason for what is kept, without the words of a tool or a page.
    """

    def __init__(self, why: str, error: str = "", plain: str = "") -> None:
        super().__init__(why)
        self.why = why
        self.error = error or f"Stopped: {why}."
        self.plain = plain or self.error
        self.logged = False  # the call that hit the limit has its row in the audit log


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
    # A remote mutation could have landed even when its transport failed.
    uncertain_effect: bool = False
    # It could send, submit, pay or change something outside SPA (a commit, ADR-0070).
    commit: bool = False
    discovery: bool = False
    # Something may have left, but SPA cannot say it was this or that it was taken: a script's
    # request, a form the site refused or one posted by a step that then failed, or a button
    # pressed in an app window after text went into it. Trying again could send it twice.
    may_have_sent: bool = False
    # The app window this step put text or a choice into; 0 when it put none (ADR-0070).
    entered: int = 0


@dataclass
class Action:
    """One tool run, noted before it starts, so that no ending can lose it (ADR-0075).

    ``target`` is short and masked: a file's name, a site, an app or part of an address, never
    a value that was typed."""

    call_id: str
    tool: str
    target: str = ""
    state: Literal["pending", "ok", "failed", "uncertain"] = "pending"
    acts: bool = True  # False for a tool that only looks: it is not kept with the chat
    seq: int = 0  # its row in the chat store, 0 before it has one


def _addresses_in(messages: list[Message]) -> tuple[set[str], set[str]]:
    """What a saved chat shows as really seen, and what the model made up. Seen: the user's
    messages (without the lines of folded steps, which quote calls, and SPA's note about skills)
    and what tools returned.
    Never the model's own words."""
    seen: set[str] = set()
    guessed: set[str] = set()
    put_in: dict[str | None, set[str]] = {}
    for m in messages:
        for c in m.tool_calls or ():
            put_in[c.id] = addresses.in_text(json.dumps(c.arguments, ensure_ascii=False))
        if m.role == "user":
            seen |= addresses.in_text(m.content.split(EARLIER)[0].split(NOTE_START)[0])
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
    # Short-lived clarification only. Never included in saved history or events.
    pending_question: Pending | None = None
    # Files and folders the user attached in this chat: reading them does not ask (ADR-0073).
    # Kept apart from ``said``, whose words other rules read.
    attached: list[Path] = field(default_factory=list)

    def load_history(
        self,
        messages: list[Message],
        tainted: bool | None = None,
        private: bool | None = None,
        read_text: bool | None = None,
    ) -> None:
        """Replace the conversation when switching chats; unknown trust flags fail safe."""
        self.history = list(messages)
        self.tainted = may_hold_untrusted(messages) if tainted is None else tainted
        self.private = may_hold_untrusted(messages) if private is None else private
        # Unknown counts as yes: the words alone don't show whether a file was read.
        self.read_text = bool(messages) if read_text is None else read_text
        self.loaded = {}
        self.said = []
        self.attached = []
        self.addresses, self.guessed = _addresses_in(messages)
        self.pieces.clear()
        self.skills_used = {
            str((c.arguments or {}).get("name")): None
            for m in messages
            for c in m.tool_calls or ()
            if c.name == "use_skill"
        }
        self.after_undo_or_reject = False
        self.pending_question = None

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
        # User-authored goal for a clarification. Never use it to grant general permissions.
        self.discovery_request = ""
        self.untracked = Untracked()
        self.grants: set[str] = set()
        self.rejected: set[str] = set()
        self.deadline = deadline
        self.steps: list[StepTrace] = []
        # What may have changed something, and the tool run of the call at hand (ADR-0075).
        self.actions: list[Action] = []
        self.running: Action | None = None
        self.skills_used: list[str] = []
        # What the skills loaded in this task allow (ADR-0079); None while no skill has a list.
        self.allowed_tools: set[str] | None = None
        self.limited_by: list[str] = []
        self.applied_fixes: list[int] = []
        self.recalled_lessons: list[int] = []
        self.after_undo_or_reject: bool = False
        # False once the task did something that must not happen twice (ADR-0054).
        self.repeatable: bool = True
        self.doubted: bool = False  # the check found the task not done
        # It ended with a question for the user, and the answers offered with it (ADR-0066).
        self.asked: bool = False
        self.end: str = ""  # the TaskEnd kind the task ended with
        self.choices: list[str] = []
        self.answer: str = ""
        self.tainted_at_end: bool = False
        self.completed: bool = False
        self.cancelled: bool = False
        self.chat_id = chat_id
        # Who started it: "user", "summon" (the hotkey, with a selection) or "watch" (ADR-0060).
        self.initiator = initiator
        # Task-local working ledger (ADR-0072): exact artifacts, cross-step schema reminders,
        # and per-category failure counts so long tasks survive folding and escalate cleanly.
        self.artifacts: list[str] = []
        self.schema_mistakes: dict[str, str] = {}
        self.category_failures: dict[tuple[str, str], int] = {}

    def limit_tools(self, skill: str, allowed: frozenset[str]) -> None:
        """Each skill with a list takes tools away; a second one never gives any back."""
        kept = self.allowed_tools
        self.allowed_tools = set(allowed) if kept is None else kept & allowed
        self.limited_by.append(skill)

    def may_use(self, tool: str) -> bool:
        """Whether the skills loaded in this task leave ``tool``; SPA's helpers always stay."""
        return self.allowed_tools is None or tool in HELPERS or tool in self.allowed_tools

    def note_artifact(self, item: str, *, limit: int = 8) -> None:
        clean = " ".join(item.split()).strip(".,;:)")[:140]
        if clean and clean not in self.artifacts:
            self.artifacts.append(clean)
            if len(self.artifacts) > limit:
                del self.artifacts[:-limit]

    def note_schema_mistake(self, tool_name: str, error_line: str) -> None:
        clean = " ".join(error_line.split())[:160]
        if clean:
            self.schema_mistakes[tool_name] = clean
            if len(self.schema_mistakes) > 4:
                oldest = next(iter(self.schema_mistakes))
                self.schema_mistakes.pop(oldest, None)

    def clear_schema_mistake(self, tool_name: str) -> None:
        self.schema_mistakes.pop(tool_name, None)

    def note_category_failure(self, tool_name: str, category: str) -> int:
        key = (tool_name, category)
        count = self.category_failures.get(key, 0) + 1
        self.category_failures[key] = count
        return count

    @property
    def id(self) -> str:
        return str(self.info["id"])

    @property
    def key(self) -> str:
        return str(self.info["key"])
