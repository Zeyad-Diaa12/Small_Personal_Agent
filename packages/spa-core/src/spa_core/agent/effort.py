"""The adaptive effort ladder (ADR-0056): code decides, step by step, when the model thinks.

Thinking costs tokens and time on small models, so it is off by default and raised only by
events the loop sees for itself: a step that failed its check, a tool error, a loop nudge, two
invalid calls in a row, an outcome check that asked for a retry, or text written by others
coming in. A verified step lowers it again. Whether thinking helped is measured per model and
per surface (tool calls, or acting on a screen or page); an unmeasured model never thinks on
its own. The profile is handed in by the composition root, so this module knows nothing of the
runtime (ADR-0025).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from spa_model import GenerationConfig

MODES = ("off", "auto", "always")
SURFACES = ("tools", "screen")
TRIGGERS = (
    "verify_failed",  # a step's own check found it did not happen (ADR-0046)
    "recovery_error",  # a tool failed
    "loop_nudge",  # the loop guard saw the same thing again
    "invalid_twice",  # two invalid calls in a row
    "outcome_retry",  # the outcome check sent the task back (ADR-0054)
    "read_others_text",  # the chat just read text written by others
)
DEFAULT_THINK_TOKENS = 1024  # per step, when the profile does not say
TASK_STEPS = 4  # a task may think for this many steps' worth of tokens, unless the profile says


@dataclass(frozen=True)
class EffortProfile:
    """What was measured for the loaded model (``runtime.profiles.effort_of``)."""

    think_helps: Mapping[str, bool] = field(default_factory=dict)
    think_max_tokens: int = 0
    step_up: str | None = None
    task_think_tokens: int = 0  # 0 = TASK_STEPS steps' worth

    @classmethod
    def from_data(cls, data: Mapping[str, Any] | None) -> EffortProfile:
        """A profile from plain data, ignoring anything malformed."""
        if not isinstance(data, Mapping):
            return cls()
        helps = data.get("think_helps")
        helps = {
            str(k): v is True
            for k, v in (helps.items() if isinstance(helps, Mapping) else ())
            if k in SURFACES
        }
        step_up = data.get("step_up")
        return cls(
            think_helps=helps,
            think_max_tokens=_count(data.get("think_max_tokens")),
            step_up=step_up if isinstance(step_up, str) and step_up else None,
            task_think_tokens=_count(data.get("task_think_tokens")),
        )

    @property
    def per_step(self) -> int:
        return self.think_max_tokens or DEFAULT_THINK_TOKENS

    @property
    def per_task(self) -> int:
        return self.task_think_tokens or self.per_step * TASK_STEPS


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


@dataclass(frozen=True)
class EffortDecision:
    """How the next reply is asked for. ``rung`` 0 is as usual; 1 thinks; 2 also names the
    larger model to step up to. ``dropped`` says why a raised rung does not think this time:
    "not_helpful" (not measured to help on this surface), "budget" (the task's thinking
    tokens are spent); the loop adds "no_room" (the request leaves too little room) and
    "cutoff" (thinking used up the reply's room)."""

    rung: int = 0
    thinking: bool | None = None
    reasoning_budget: int | None = None
    reason: str = ""
    dropped: str = ""
    step_up: str | None = None

    def apply(self, config: GenerationConfig) -> GenerationConfig:
        if self.thinking is None:
            return config
        return replace(config, thinking=self.thinking, reasoning_budget=self.reasoning_budget)


class EffortLadder:
    """One task's ladder. ``decide`` before each reply; ``note`` a trigger and ``succeeded``
    after the step; ``spend`` what a reply thought; ``cut_off`` when thinking used up the room."""

    def __init__(
        self,
        mode: str,
        profile: EffortProfile | None = None,
        *,
        supports_thinking: bool = False,
        allow_step_up: bool = False,
    ) -> None:
        self.mode = mode if mode in MODES else "auto"
        self.profile = profile or EffortProfile()
        self.supports = supports_thinking
        self._top = 2 if allow_step_up and self.profile.step_up else 1
        self._rung = 0
        self._reason = ""
        self._spent = 0
        self._raised_now = False  # one raise per step
        self._unannounced = False  # a raise not yet decided on
        self._budget_told = False  # the spent budget is said once a task

    @property
    def rung(self) -> int:
        return self._rung

    @property
    def spent(self) -> int:
        return self._spent

    @property
    def reason(self) -> str:
        """The trigger behind the current rung ("" at the bottom)."""
        return self._reason

    def note(self, trigger: str) -> None:
        """A trigger from the last step raises the ladder by one rung, once per step."""
        if trigger not in TRIGGERS:
            raise ValueError(f"unknown effort trigger: {trigger}")
        if self.mode != "auto" or self._raised_now:
            return
        self._raised_now = True
        self._reason = trigger
        if self._rung < self._top:
            self._rung += 1
            self._unannounced = True

    def succeeded(self) -> None:
        """A step whose calls all worked and checked out: one rung down."""
        self._raised_now = False
        if self._rung:
            self._rung -= 1
            if not self._rung:
                self._reason = ""

    def spend(self, tokens: int) -> None:
        self._spent += max(0, int(tokens or 0))

    def cut_off(self) -> None:
        """Thinking used up the reply's room: back to the bottom rung for this task's ladder."""
        self._rung = 0
        self._reason = ""
        self._unannounced = False

    def decide(self, surface: str) -> EffortDecision:
        """How to ask for the next reply, on ``surface`` ("tools" or "screen")."""
        self._raised_now = False
        announce, self._unannounced = self._unannounced, False
        if self.mode == "off":
            return EffortDecision()
        if self.mode == "always":
            if not self.supports:
                return EffortDecision()
            rung, reason = max(self._rung, 1), self._reason or "always"
        elif self._rung:
            rung, reason = self._rung, self._reason
        else:
            return EffortDecision()
        step_up = self.profile.step_up if (rung >= 2 and self._top >= 2) else None
        if not self.supports:
            return (
                EffortDecision(rung=rung, reason=reason, step_up=step_up)
                if step_up
                else EffortDecision()
            )
        left = self.profile.per_task - self._spent
        if self.mode == "auto" and not self.profile.think_helps.get(surface, False):
            return EffortDecision(
                rung=rung if step_up else 0,
                reason=reason,
                dropped="not_helpful" if announce else "",
                step_up=step_up,
            )
        if left <= 0:
            told, self._budget_told = self._budget_told, True
            return EffortDecision(
                rung=rung if step_up else 0,
                reason=reason,
                dropped="" if told else "budget",
                step_up=step_up,
            )
        return EffortDecision(
            rung=rung,
            thinking=True,
            reasoning_budget=min(self.profile.per_step, left),
            reason=reason,
            step_up=step_up,
        )
