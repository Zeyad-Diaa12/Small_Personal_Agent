"""What the steps of one task share, and what each part of a step says comes next (ADR-0075).

``Agent._loop`` runs a task as ``prepare_step``, ``ask_model``, then ``check_answer`` or
``run_calls``. They work on one ``TurnState`` and return ``NextStep`` or ``Answered``. A turn can be
made before the model is looked up, so a task that never reaches a model has one too.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from spa_model import (
    BackendError,
    GenerationConfig,
    Image,
    Message,
    ModelBackend,
    ToolCall,
    ToolSpec,
)

from spa_core.agent import judge
from spa_core.agent.attachments import Attached, Selection
from spa_core.agent.effort import EffortDecision, EffortLadder
from spa_core.agent.guards import LoopGuard
from spa_core.agent.service_task import ServiceTask
from spa_core.agent.state import SessionState, StepTrace, TaskRun
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.tools.base import Tool


@dataclass(frozen=True)
class NextStep:
    """The task goes on: the model is asked again."""


@dataclass(frozen=True)
class Answered:
    """The task ends with this answer, or with this question for the user."""

    answer: str
    asked: bool = False


@dataclass
class TurnState:
    """One task from the user's message to its end."""

    run: TaskRun
    session: SessionState  # the open chat
    audit: AuditLog
    save: Callable[[list[Message]], None]  # keeps the chat's history and its trust marks
    text: str  # the user's message as they wrote it
    attached: Attached
    settings: Settings  # as they were when the task started
    config: GenerationConfig
    guard: LoopGuard
    guide: ServiceTask
    # The user's goal: the message, or the request it answers a question about.
    request: str
    selection: Selection | None  # text selected in another app that belongs to the request
    shown: str  # the message as the chat keeps it
    # The conversation: a summary and the turns before this one, then this task's own messages,
    # which start with the user's.
    summary: str
    history: list[Message]
    messages: list[Message]
    asked_back: bool = False  # the message answers a question from the task before
    skill_note: str = ""  # the skills the message seems to be about; kept with it (ADR-0079)
    closed: str | None = None  # what the task ended with, once it has (ADR-0075)

    # Known once the model was looked up.
    backend: ModelBackend | None = None
    can_see: bool = False
    base: str = ""  # the system prompt without the summary
    profile: dict[str, str] = field(default_factory=dict)
    defaults: list[dict[str, str]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    piece: int = 0  # characters of a big text shown at once (ADR-0037)
    ladder: EffortLadder = field(default_factory=lambda: EffortLadder("off"))

    # What the steps so far did.
    done: list[judge.Step] = field(default_factory=list)  # tool calls, for the check at the end
    latest: dict[str, str] = field(default_factory=dict)  # the newest read of each window
    surface: str = "tools"  # where the last step acted
    invalid_in_row: int = 0
    stepped_up: str | None = None  # the bigger model already asked for
    # Said or done once per task.
    recalled: bool = False
    nudged: bool = False
    emptied: bool = False
    retried: bool = False
    revived: bool = False  # the model server that died was started again (ADR-0075)
    told_to_ask: bool = False
    fired_hooks: set[str] = field(default_factory=set)

    @property
    def model(self) -> ModelBackend:
        """The model that answers; an error that says so while there is none."""
        if self.backend is None:
            raise BackendError("The model is not ready yet. Check Settings > Model.")
        return self.backend

    @property
    def may_be_continued(self) -> bool:
        """Whether a question back leaves the request open for the user's next message: nothing
        was changed or refused yet."""
        asks_for_something = self.selection is not None or self.guide.action or self.guide.matches
        return bool(
            asks_for_something and not any(s.mutation for s in self.done) and not self.run.rejected
        )


@dataclass
class ModelStep:
    """One request to the model and what it was offered."""

    number: int
    tools: dict[str, Tool]
    specs: list[ToolSpec]
    system: Message
    effort: EffortDecision
    config: GenerationConfig
    seen: Image | None = None  # the picture the model saw, for the first call of its reply
    think_tokens: int = 0  # what the reply thought, counted for its first call


@dataclass
class Batch:
    """The tool calls of one reply while they run."""

    calls: tuple[ToolCall, ...]
    nudge: str | None = None  # a note for the next result
    to_ask: bool = False  # the next result says how to ask the user
    pause: str = ""  # why the calls after this one do not run
    triggers: list[str] = field(default_factory=list)  # reasons to think harder (ADR-0056)
    traces: list[StepTrace] = field(default_factory=list)
    shots: list[tuple[str, Image]] = field(default_factory=list)
