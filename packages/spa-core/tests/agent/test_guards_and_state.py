"""Direct unit tests for ``LoopGuard``, ``SessionState``, and ``TaskRun``."""

from __future__ import annotations

import pytest
from spa_core.agent.guards import (
    FAILS_IN_A_ROW,
    UNCHANGED,
    UNCHANGED_TO_NUDGE,
    UNCHANGED_TO_STOP,
    LoopGuard,
)
from spa_core.agent.state import OutOfSteps, SessionState
from spa_model import Message, ToolCall


def test_loop_guard_blocks_third_identical_result_and_stops_on_repeats() -> None:
    guard = LoopGuard(max_calls=10)
    call = ToolCall("read_file", {"path": "/a"}, '{"path": "/a"}', "c1")
    assert guard.check_duplicate_call(call) is None
    guard.record_call_result(call, "same")
    assert guard.check_duplicate_call(call) is None
    guard.record_call_result(call, "same")

    # Third identical call returns a refusal error (counts as failure 1).
    first_refusal = guard.check_duplicate_call(call)
    assert first_refusal is not None and "same result both times" in first_refusal
    # Fourth gets the repeat warning (failure 2).
    second_refusal = guard.check_duplicate_call(call)
    assert second_refusal is not None and "failed the same way before" in second_refusal
    # Fifth stops the task (failure 3).
    with pytest.raises(OutOfSteps):
        guard.check_duplicate_call(call)


def test_loop_guard_tracks_consecutive_failures_and_call_budget() -> None:
    guard = LoopGuard(max_calls=2)
    guard.consume_call()
    guard.consume_call()
    with pytest.raises(OutOfSteps):
        guard.consume_call()

    for _ in range(FAILS_IN_A_ROW - 1):
        assert not guard.note_step_outcome("Error: boom")
    assert not guard.note_step_outcome("ok")
    for _ in range(FAILS_IN_A_ROW - 1):
        assert not guard.note_step_outcome("Error: still failing")
    assert guard.note_step_outcome("Error: eighth failure")


def test_session_state_load_history_resets_ephemeral_chat_state() -> None:
    session = SessionState()
    session.said.append("hello")
    session.loaded["computer__click"] = None
    session.load_history([Message("user", "hi"), Message("assistant", "hey")])
    assert session.said == []
    assert session.loaded == {}
    assert not session.tainted
    assert not session.private
    assert session.add_note("(undone)") is not None
    assert "(undone)" in session.history[-1].content


def test_the_same_words_on_every_step_get_a_nudge_then_stop_the_task() -> None:
    """A small model said the same sentence on 20 steps while clicking at random (v0.2.0)."""
    from spa_core.agent.guards import NO_PROGRESS, SAME_TEXT_TO_NUDGE, SAME_TEXT_TO_STOP

    guard = LoopGuard(max_calls=50)
    said = "I opened the site.  Now you can search on the page."
    for _ in range(SAME_TEXT_TO_NUDGE - 1):
        assert guard.note_text(said) is None
    assert guard.note_text("I opened the site. now you can search on the page.") == NO_PROGRESS
    assert guard.note_text("") is None  # a step with no words is not a repeat
    assert guard.note_text("Now reading the second page.") is None  # new words start over
    for _ in range(SAME_TEXT_TO_NUDGE - 1):
        guard.note_text(said)
    for _ in range(SAME_TEXT_TO_STOP - SAME_TEXT_TO_NUDGE):
        assert guard.note_text(said) == NO_PROGRESS
    with pytest.raises(OutOfSteps, match="same thing"):
        guard.note_text(said)


def test_actions_that_change_nothing_get_a_nudge_then_stop_the_task() -> None:
    from spa_core.agent.guards import NO_PROGRESS, UNCHANGED_TO_NUDGE, UNCHANGED_TO_STOP

    guard = LoopGuard(max_calls=50)
    same = "<web_page>\nPage: A - http://x/\nNothing on the page changed.\n</web_page>"
    for _ in range(UNCHANGED_TO_NUDGE - 1):
        assert guard.note_result(same) is None
    assert guard.note_result('Page: A\nadded: [3] link "B"') is None  # progress resets
    for _ in range(UNCHANGED_TO_NUDGE - 1):
        assert guard.note_result(same) is None
    assert guard.note_result(same) == NO_PROGRESS
    for _ in range(UNCHANGED_TO_STOP - UNCHANGED_TO_NUDGE - 1):
        guard.note_result(same)
    with pytest.raises(OutOfSteps, match="changed nothing"):
        guard.note_result(same)


def test_a_watching_tool_may_give_the_same_result_five_times() -> None:
    """Waiting and looking again is how an app or a page is watched (ADR-0053)."""
    guard = LoopGuard(max_calls=50)
    call = ToolCall("browser_wait", {"seconds": 1}, '{"seconds": 1}', "c1")
    for _ in range(5):
        assert guard.check_duplicate_call(call, watching=True) is None
        guard.record_call_result(call, "same")
    refusal = guard.check_duplicate_call(call, watching=True)
    assert refusal is not None and "5 times" in refusal


def test_a_change_starts_the_watching_count_again() -> None:
    guard = LoopGuard(max_calls=50)
    call = ToolCall("browser_read", {}, "{}", "c1")
    for result in ["loading"] * 4 + ["ready"] * 4:
        assert guard.check_duplicate_call(call, watching=True) is None
        guard.record_call_result(call, result)


def test_waiting_does_not_count_toward_the_nothing_changed_stop() -> None:
    guard = LoopGuard(max_calls=50)
    for _ in range(UNCHANGED_TO_STOP + 2):
        assert guard.note_result(f"Page: x\n{UNCHANGED}", watching=True) is None
    # An action that changes nothing still counts, with a wait in between.
    for _ in range(UNCHANGED_TO_NUDGE - 1):
        assert guard.note_result(UNCHANGED) is None
        assert guard.note_result(UNCHANGED, watching=True) is None
    assert guard.note_result(UNCHANGED) is not None
