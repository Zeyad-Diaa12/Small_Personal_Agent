"""Loop and budget guards for a single task (ADR-0016 notes, 2026-12-05 / 2026-12-06).

Stops small models from spinning on identical failures, unchanged repeated calls, or long
chains of failed steps without burning through the full step ceiling.
"""

from __future__ import annotations

import json

from spa_model import ToolCall

from spa_core.agent.state import OutOfSteps

# The same tool failing with the same error this often ends the task (2026-12-05).
REPEATS_TO_STOP = 3
# This many failed calls in a row, of any kind, means no progress (2026-12-06).
FAILS_IN_A_ROW = 8

_REPEAT_CALL_ERROR = (
    "Error: you made this exact call twice and got the same result both times; "
    "it will not change. Do something else, or tell the user what is in the way."
)


class LoopGuard:
    """Tracks per-task budgets, repeated errors, repeated identical calls, and failure streaks."""

    def __init__(self, max_calls: int) -> None:
        self.calls_left = max_calls
        self.failed_in_a_row = 0
        # How often each (tool, first-line error) failed in this task.
        self._failures: dict[tuple[str, str], int] = {}
        # The last two results of each exact call in this task.
        self._results: dict[str, list[str]] = {}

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
        return f"{call.name} {json.dumps(call.arguments, sort_keys=True, default=str)}"

    def check_duplicate_call(self, call: ToolCall) -> str | None:
        """If the exact call already returned the same result twice, return a refusal error
        (or raise ``OutOfSteps`` on the third refusal); otherwise return ``None``."""
        sig = self.call_signature(call)
        seen = self._results.get(sig, [])
        if len(seen) == 2 and seen[0] == seen[1]:
            return self.record_failure(call.name, _REPEAT_CALL_ERROR)
        return None

    def record_call_result(self, call: ToolCall, result: str) -> None:
        """Remember the latest two results for ``call``'s exact signature."""
        sig = self.call_signature(call)
        seen = self._results.get(sig, [])
        self._results[sig] = [*seen, str(result)][-2:]

    def record_failure(self, tool_name: str, result: str) -> str:
        """Record a failure for ``tool_name``; warn on the 2nd identical error, stop on the 3rd."""
        error = (result.strip().splitlines() or [""])[0][:200]
        key = (tool_name, error)
        self._failures[key] = self._failures.get(key, 0) + 1
        times = self._failures[key]
        if times >= REPEATS_TO_STOP:
            raise OutOfSteps(f"{tool_name} failed the same way {times} times ({error})")
        if times > 1:
            return (
                f"{result}\n\nThis failed the same way before. Do not try it again: tell the "
                "user what went wrong and what they could do."
            )
        return result

    def note_step_outcome(self, result: str) -> bool:
        """Update consecutive-failure streak; return True when the streak hits the stop limit."""
        self.failed_in_a_row = self.failed_in_a_row + 1 if str(result).startswith("Error") else 0
        return self.failed_in_a_row >= FAILS_IN_A_ROW
