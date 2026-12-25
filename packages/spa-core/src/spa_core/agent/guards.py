"""Loop and budget guards for a single task (ADR-0016 notes, 2026-12-05 / 2026-12-06).

Stops small models from spinning on identical failures, unchanged repeated calls, or long
chains of failed steps without burning through the full step ceiling.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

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
        self._observations: set[str] = set()
        self._selections: list[tuple[object, ...]] = []
        self._uncertain: set[str] = set()
        self._chosen: dict[str, str] = {}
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

    def uncertain(self, identity: str) -> None:
        """A potentially irreversible write lacked confirmation. Never replay in this task."""
        self._uncertain.add(identity)

    def chose(self, choice: tuple[str, str] | None) -> None:
        """An item was chosen: (the write that now means it, the item)."""
        if choice is not None:
            self._chosen[choice[0]] = choice[1]

    def about(self, identity: str) -> str:
        """The write together with the item it means now. Coming back to an item whose write is
        unconfirmed gives the same name again, so it stays blocked."""
        item = self._chosen.get(identity)
        return identity if item is None else f"{identity} {item}"

    def check_write(self, identity: str) -> str | None:
        if identity not in self._uncertain:
            return None
        return self.record_failure(
            "unconfirmed_write",
            "Error: this operation may already have happened. Nothing repeated. "
            "Check the affected object or ask the user.",
        )

    def check_selection(
        self, target: tuple[object, ...] | None, tool: str = "computer__click"
    ) -> str | None:
        """A changing sidebar or new snapshot id cannot justify another identical selection."""
        if target is None:
            return None
        # Compare a repeated suffix, not all prior visits. A/B/A/B is a cycle,
        # while A/B/A/C is exploration. Observations do not interrupt a cycle.
        for size in (1, 2, 3, 4):
            if (
                len(self._selections) >= size * 2
                and self._selections[-size] == target
                and self._selections[-2 * size : -size] == self._selections[-size:]
            ):
                break
        else:
            return None
        return self.record_failure(
            tool,
            "Error: repeated selection of the same control in the same state. Nothing clicked. "
            "Check the value you meant to change. Use its own choices, or ask the user for help.",
        )

    def invalidate_observations(self) -> None:
        """Clear cached read-only observations after a stale-target error so a required
        re-read is not blocked by a prior duplicate-read cap."""
        for sig in self._observations:
            self._results.pop(sig, None)
        self._observations.clear()

    def after_change(self, selection: tuple[object, ...] | None = None) -> None:
        """A prior read may now be stale. Never clear retries of the action itself."""
        if selection is None:
            self._selections.clear()
        else:
            self._selections = [*self._selections[-7:], selection]
        self.invalidate_observations()

    def record_call_result(self, call: ToolCall, result: str, *, observation: bool = False) -> None:
        """Remember the latest results for ``call``'s exact signature."""
        sig = self.call_signature(call)
        if observation:
            self._observations.add(sig)
        else:
            self._observations.discard(sig)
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
            said = f"{tool_name} failed the same way {times} times"
            raise OutOfSteps(f"{said} ({error})", plain=f"The tool {said}.")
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


class CircuitBreaker:
    """Session-scoped Closed → Open → Half-Open breaker for flaky external endpoints (ADR-0072).

    Prevents an offline MCP server or unreachable web/external tool from burning step budgets and
    timeouts repeatedly. After ``cooldown_seconds``, one half-open probe is allowed through.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 45.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = max(1, failure_threshold)
        self._cooldown = max(0.0, cooldown_seconds)
        self._clock = clock
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, float] = {}
        self._probing: set[str] = set()

    def state(self, key: str) -> str:
        opened = self._opened_at.get(key)
        if opened is None:
            return "closed"
        if self._clock() - opened >= self._cooldown:
            return "half_open"
        return "open"

    def check(self, key: str) -> str | None:
        """Return a fast-fail error if ``key``'s circuit is open, else ``None``."""
        st = self.state(key)
        if st == "open":
            remaining = max(1, int(self._cooldown - (self._clock() - self._opened_at[key])))
            return (
                f"Error: '{key}' failed repeatedly and is temporarily paused ({remaining}s "
                "cooldown). Try an alternative tool or approach, or tell the user it is "
                "unavailable."
            )
        if st == "half_open":
            if key in self._probing:
                return f"Error: '{key}' is already being probed. Wait or try another approach."
            self._probing.add(key)
        return None

    def release(self, key: str) -> None:
        """Give back the probe slot of a call that proved nothing about the endpoint: the circuit
        stays half open and the next call may probe."""
        self._probing.discard(key)

    def record_success(self, key: str) -> None:
        self._failures.pop(key, None)
        self._opened_at.pop(key, None)
        self._probing.discard(key)

    def record_failure(self, key: str) -> bool:
        """Record an endpoint failure. Returns True when the circuit just opened."""
        was_probing = key in self._probing
        self._probing.discard(key)
        count = self._failures.get(key, 0) + 1
        self._failures[key] = count
        if was_probing or count >= self._threshold:
            self._opened_at[key] = self._clock()
            return True
        return False

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._failures.clear()
            self._opened_at.clear()
            self._probing.clear()
            return
        self._failures.pop(key, None)
        self._opened_at.pop(key, None)
        self._probing.discard(key)
