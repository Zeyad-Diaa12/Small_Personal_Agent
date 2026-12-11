"""Loop and budget guards for a single task (ADR-0016 notes, 2026-12-05 / 2026-12-06).

Stops small models from spinning on identical failures, unchanged repeated calls, or long
chains of failed steps without burning through the full step ceiling.
"""

from __future__ import annotations

import json

from spa_model import ToolCall

from spa_core.agent.state import OutOfSteps
from spa_core.shared.text import NO_CHANGE_MARK

# A call that gave the same result this often is refused. Tools that only watch something
# that changes by itself get more looks (ADR-0053).
SAME_RESULTS = 2
WATCHED_RESULTS = 5
# The same tool failing with the same error this often ends the task (2026-12-05).
REPEATS_TO_STOP = 3
# This many failed calls in a row, of any kind, means no progress (2026-12-06).
FAILS_IN_A_ROW = 8
# The same words from the model on this many steps in a row: a nudge, then a stop (2026-12-07).
SAME_TEXT_TO_NUDGE = 3
SAME_TEXT_TO_STOP = 8
# Browser actions in a row that changed nothing on the page: a nudge, then a stop (2026-12-07).
UNCHANGED_TO_NUDGE = 4
UNCHANGED_TO_STOP = 6
UNCHANGED = NO_CHANGE_MARK
NO_PROGRESS = (
    "You are repeating yourself and the task is not moving. Try a different way, or tell the "
    "user what is in the way."
)

_REPEAT_CALL_ERROR = (
    "Error: you made this exact call twice and got the same result both times; "
    "it will not change. Do something else, or tell the user what is in the way."
)
_WATCHED_ERROR = (
    f"Error: you looked {WATCHED_RESULTS} times and got the same result every time; it is not "
    "changing. Do something else, or tell the user what is in the way."
)


class LoopGuard:
    """Tracks per-task budgets, repeated errors, repeated identical calls, and failure streaks."""

    def __init__(self, max_calls: int) -> None:
        self.calls_left = max_calls
        self.failed_in_a_row = 0
        # How often each (tool, first-line error) failed in this task.
        self._failures: dict[tuple[str, str], int] = {}
        # The latest results of each exact call in this task.
        self._results: dict[str, list[str]] = {}
        # What the model said last and how many steps in a row; actions that changed nothing.
        self._last_said = ""
        self.same_text_in_a_row = 0
        self.unchanged_in_a_row = 0

    def consume_call(self) -> None:
        """Consume one tool-call slot, or stop the task when the budget is exhausted."""
        if self.calls_left == 0:
            raise OutOfSteps(
                "this task reached its tool-call limit",
                "SPA reached the tool-call limit for this task.",
            )
        self.calls_left -= 1

    @staticmethod
    def call_signature(call: ToolCall) -> str:
        # Arguments that did not parse are told apart by what the model wrote.
        if call.arguments is None:
            arguments: object = call.raw_arguments
        else:
            arguments = dict(call.arguments)
            if isinstance(arguments.get("label"), str):
                arguments["label"] = arguments["label"].strip().strip("\"'")
        return f"{call.name} {json.dumps(arguments, sort_keys=True, default=str)}"

    def check_duplicate_call(self, call: ToolCall, watching: bool = False) -> str | None:
        """If the exact call already returned the same result twice (five times for a tool that
        watches), return a refusal error, or raise ``OutOfSteps`` on the third refusal;
        otherwise return ``None``."""
        times = WATCHED_RESULTS if watching else SAME_RESULTS
        seen = self._results.get(self.call_signature(call), [])[-times:]
        if len(seen) == times and len(set(seen)) == 1:
            return self.record_failure(
                call.name, _WATCHED_ERROR if watching else _REPEAT_CALL_ERROR
            )
        return None

    def record_call_result(self, call: ToolCall, result: str) -> None:
        """Remember the latest results for ``call``'s exact signature."""
        sig = self.call_signature(call)
        seen = self._results.get(sig, [])
        self._results[sig] = [*seen, str(result)][-WATCHED_RESULTS:]

    def record_failure(self, tool_name: str, result: str, shown: str | None = None) -> str:
        """Record a failure for ``tool_name``; warn on the 2nd identical error, stop on the 3rd.
        Errors are told apart by the first line of ``result``. ``shown`` is what the model gets
        when that is more than the error, such as the error with a recovery hint."""
        error = (result.strip().splitlines() or [""])[0][:200]
        key = (tool_name, error)
        self._failures[key] = self._failures.get(key, 0) + 1
        times = self._failures[key]
        if times >= REPEATS_TO_STOP:
            raise OutOfSteps(f"{tool_name} failed the same way {times} times ({error})")
        shown = result if shown is None else shown
        if times > 1:
            return (
                f"{shown}\n\nThis failed the same way before. Do not try it again: tell the "
                "user what went wrong and what they could do."
            )
        return shown

    def note_step_outcome(self, result: str, ok: bool | None = None) -> bool:
        """Update consecutive-failure streak; return True when the streak hits the stop limit."""
        failed = (not ok) if ok is not None else str(result).startswith("Error")
        self.failed_in_a_row = self.failed_in_a_row + 1 if failed else 0
        return self.failed_in_a_row >= FAILS_IN_A_ROW

    def note_text(self, text: str) -> str | None:
        """Count the same words step after step; a nudge on a repeat, a stop past the limit.

        Clicks at random can succeed and so never count as failures (v0.2.0 report); the
        model saying the same thing step after step is the sign that nothing is moving."""
        key = " ".join(str(text).casefold().split())
        if not key:
            return None
        same = key == self._last_said
        self._last_said = key
        self.same_text_in_a_row = self.same_text_in_a_row + 1 if same else 1
        times = self.same_text_in_a_row
        if times >= SAME_TEXT_TO_STOP:
            raise OutOfSteps(f"the model said the same thing {times} steps in a row")
        return NO_PROGRESS if times >= SAME_TEXT_TO_NUDGE else None

    def note_result(
        self, result: str, watching: bool = False, *, read_only: bool = False
    ) -> str | None:
        """Count actions in a row that changed nothing; a nudge, then a stop past the limit.
        Waiting and read-only lookups neither count toward nor reset the unchanged streak."""
        if watching or read_only:
            return None
        if UNCHANGED not in str(result):
            self.unchanged_in_a_row = 0
            return None
        self.unchanged_in_a_row += 1
        if self.unchanged_in_a_row >= UNCHANGED_TO_STOP:
            raise OutOfSteps(f"{self.unchanged_in_a_row} actions in a row changed nothing")
        return NO_PROGRESS if self.unchanged_in_a_row >= UNCHANGED_TO_NUDGE else None
