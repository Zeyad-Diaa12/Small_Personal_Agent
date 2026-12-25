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


def test_repeated_ui_selection_stops_before_third_click_with_changing_output(harness):
    from spa_core.tools.base import tool
    from spa_model import ModelResponse

    clicks = []
    schema = {"type": "object", "properties": {}}

    def click(args):
        clicks.append(args)
        return f"Window changed: new Group [{100 + len(clicks)}]"

    selection = tool(
        "computer__click",
        "Select",
        schema,
        risk="sensitive",
        run=click,
        prepare=lambda a: a | {"_selection": (1, 2, "TreeItem", "Green", False)},
    )
    view = tool(
        "computer__get_window_state",
        "Read",
        schema,
        risk="read_only",
        run=lambda a: f"Unrelated update {len(clicks)}",
    )
    replies = []
    for i in range(5):
        args = {"label": "Green"} if i % 2 else {"element_index": 20 + i}
        replies.append(
            ModelResponse(
                text=f"Plan {i} " * 100,
                tool_calls=(ToolCall(selection.name, args, "", f"c{i}"),),
            )
        )
        if i != 4:
            replies.append(ModelResponse.of_call(view.name, {}))
    replies.append(ModelResponse.of_text("The selection is still unconfirmed."))
    h = harness(replies, extra=[selection, view])
    h.settings.approval_mode = "auto"
    h.agent.submit("Select Green")
    h.wait_for("task.completed")
    assert len(clicks) == 2
    assert "Plan 0" not in repr(h.events)
    assert "repeated selection" in repr(h.events)


def test_selection_limit_ignores_unrelated_changes_and_intervening_reads():
    guard = LoopGuard(50)
    target = (12, 34, "TreeItem", "Workspace", False)
    for snapshot in range(2):
        assert guard.check_selection(target) is None
        guard.after_change(target)
        guard.record_call_result(
            ToolCall("computer__get_window_state", {}, "", "read"),
            f"unrelated group {snapshot}",
            observation=True,
        )
    assert guard.check_selection((*target[:-1], True)) is None
    assert "Nothing clicked" in str(guard.check_selection(target))
    assert "Nothing clicked" in str(guard.check_selection(target))
    with pytest.raises(OutOfSteps):
        guard.check_selection(target)
    guard.after_change()
    assert guard.check_selection(target) is None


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
    same = f"<web_page>\nPage: A - http://x/\n{UNCHANGED} on the page.\n</web_page>"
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


def test_computer_use_no_change_survives_reads_and_counts_non_error_failures() -> None:
    from spa_core.integrations import cua_grounding as g

    guard = LoopGuard(max_calls=50)
    cua_same = f'Clicked [46] Button "Notes".\n{g.NO_CHANGE} that SPA can see.'
    for _ in range(UNCHANGED_TO_NUDGE - 1):
        assert guard.note_result(cua_same) is None
        # Watching or read-only window reads in between must not reset the streak.
        assert guard.note_result("window_id=1 elements=50", watching=True) is None
        assert guard.note_result("window_id=1 elements=50", read_only=True) is None
    assert guard.note_result(cua_same) is not None
    for _ in range(UNCHANGED_TO_STOP - UNCHANGED_TO_NUDGE - 1):
        guard.note_result(cua_same)
        guard.note_result("window_id=1 elements=50", watching=True)
    with pytest.raises(OutOfSteps, match="changed nothing"):
        guard.note_result(cua_same)

    # A failure whose message does not start with "Error" still counts when ok=False.
    g2 = LoopGuard(max_calls=50)
    for _ in range(FAILS_IN_A_ROW - 1):
        assert not g2.note_step_outcome("No control in this window is labelled 'X'.", ok=False)
    assert g2.note_step_outcome("No control in this window is labelled 'X'.", ok=False)

    # Quoted and unquoted labels share one call signature.
    c1 = ToolCall("computer__click", {"label": '"Save"', "pid": 1}, "{}", "1")
    c2 = ToolCall("computer__click", {"label": "Save", "pid": 1}, "{}", "2")
    assert LoopGuard.call_signature(c1) == LoopGuard.call_signature(c2)


@pytest.mark.parametrize(
    ("presses", "removed"),
    [
        ("Remove Remove", 1),  # it may be gone already
        ("Remove Cherries Remove", 2),  # nothing was chosen before, so this is about the cherries
        ("Figs Remove Cherries Remove", 2),
        ("Figs Remove Figs Remove", 1),  # the app cleared the choice: still the same item
        ("Figs Remove Cherries Figs Remove", 1),  # a detour does not change that
        ("Figs Remove Cherries Remove Cherries Remove", 2),
        ("Remove Tab Remove", 1),  # a tab is not an item
    ],
)
def test_an_unconfirmed_delete_blocks_only_that_item(harness, presses, removed) -> None:
    """An app answered "Pick one first" to a Delete, and SPA then refused every later one in that
    window (real run, 2026-12-25)."""
    from spa_core.tools.base import tool
    from spa_model import ModelResponse

    done: list[str] = []

    def plan(args):
        out = args | {"_app": "pad", "window_id": 2}
        if (name := args["label"]) == "Remove":
            return out | {"_commit": "delete"}
        role = "TabItem" if name == "Tab" else "ListItem"
        # What else the press is told apart by changes as the window does.
        return out | {"_selection": (1, 2, f"List {len(done)}", role, name, False)}

    press = tool(
        "computer__click",
        "Press",
        {"type": "object", "properties": {"label": {"type": "string"}}},
        risk="sensitive",
        run=lambda a: done.append(a["label"]) or f"Clicked {a['label']} {len(done)}.",
        prepare=plan,
    )
    replies = [ModelResponse.of_call(press.name, {"label": name}) for name in presses.split()]
    h = harness([*replies, ModelResponse.of_text("Done.")], extra=[press])
    h.settings.approval_mode = "auto"
    h.agent.submit("Remove the fruit")
    h.wait_for("task.completed")
    assert done.count("Remove") == removed
    blocked = presses.split().count("Remove") > removed
    assert ("may already have happened" in repr(h.events)) == blocked


def test_only_a_choice_that_changed_something_counts_as_the_item() -> None:
    from spa_core.agent.verifier import chosen_item, commit_scope
    from spa_core.tools.base import tool

    schema = {"type": "object", "properties": {}}
    press = tool("computer__click", "Press", schema, risk="sensitive", run=lambda a: "")
    row = {"window_id": 2, "_app": "pad", "_selection": (1, 2, "", "ListItem", "Figs", False)}
    remove = {"window_id": 2, "_app": "pad", "_commit": "delete"}
    chosen = chosen_item(press, row, "Clicked Figs.")
    assert chosen and chosen[0] == commit_scope(press, remove) and "Figs" in chosen[1]
    assert chosen_item(press, row, UNCHANGED) is None
    assert chosen_item(press, row | {"_selection": None}, "Clicked Figs.") is None
    other = chosen_item(press, row | {"window_id": 3}, "Clicked Figs.")
    assert other and other[0] != chosen[0]
    # Sending and paying are one operation, whatever is chosen.
    assert chosen[0] != commit_scope(press, remove | {"_commit": "send"})
    page = tool("browser_click", "Press", schema, risk="sensitive", run=lambda a: "",
                sends_to=lambda a: "site:example.org")  # fmt: skip
    option = {"n": 4, "_selection": ("https://example.org/", "", "option", "Figs", "", "", False)}
    scope = commit_scope(page, {"n": 9, "_commit": "delete", "_site": "site:example.org"})
    picked = chosen_item(page, option, "Clicked.")
    assert picked and picked[0] == scope and "Figs" in picked[1]
    rows = [scope] + [
        commit_scope(page, {"_commit": "delete", "_site": "site:example.org", "_item": item})
        for item in ("a1", "b2")
    ]
    assert len(set(rows)) == 3
