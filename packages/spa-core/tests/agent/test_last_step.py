"""At the step budget, SPA answers from what it found instead of failing (reported 2026-12-06:
a price search ran out of steps after finding the prices, and the chat said only "That didn't
work")."""

from __future__ import annotations

from spa_model import ModelResponse


def test_the_last_step_answers_from_what_was_found(harness) -> None:
    seen_tools: list[int] = []

    def script(messages, tools):
        seen_tools.append(len(tools))
        if not tools:
            assert "step limit" in messages[-1].content
            return ModelResponse.of_text("Best price found: 79,999 EGP. I could not check Noon.")
        return ModelResponse.of_call("get_time", {})

    h = harness(script)
    h.settings.max_steps = 3
    h.agent.submit("find the best price")
    done = h.wait_for("task.completed")
    assert "79,999" in done["answer"]
    assert done["outcome"] == "unsure"
    assert seen_tools[:3] == [seen_tools[0]] * 3 and seen_tools[0] > 0 and seen_tools[3] == 0
    # The note is for that one call: the chat keeps the request and the answer, not the note.
    h.agent.submit("thanks")
    h.wait_for("task.completed")


def test_many_failures_in_a_row_stop_early_with_an_answer(harness, tmp_path) -> None:
    """No progress ends the work long before the ceiling: different calls, all failing."""
    calls = 0

    def script(messages, tools):
        nonlocal calls
        if not tools:
            return ModelResponse.of_text("I could not read any of the files.")
        calls += 1
        missing = tmp_path / "ok" / f"missing-{calls}.txt"
        return ModelResponse.of_call("read_file", {"path": str(missing)})

    h = harness(script)
    assert h.settings.max_steps == 50
    h.agent.submit("read my files")
    done = h.wait_for("task.completed")
    assert "could not read" in done["answer"] and calls == 8
    assert done["outcome"] == "unsure"
    assert any(e["kind"] == "last_answer" for e in h.audit.tail())


def test_last_answer_strips_tool_markup_marks_unsure_and_skips_learning(harness) -> None:
    """A stopped task never shows raw tool markup and never counts as done for learning."""
    from spa_core.agent.learning.gate import should_reflect
    from spa_core.agent.learning.trace import build_trace

    finished_runs = []

    def script(messages, tools):
        if not tools:
            return ModelResponse.of_text(
                "I could not find the Send report button.\n\n"
                "<tool_call>\n<function=computer__click>\n"
                '<parameter=label>"Notes"</parameter>\n</function>\n</tool_call>'
            )
        return ModelResponse.of_call("get_time", {})

    h = harness(script)
    h.agent._on_task_finished = finished_runs.append
    h.settings.max_steps = 2
    h.agent.submit("send the report")
    done = h.wait_for("task.completed")
    assert "<tool_call>" not in done["answer"]
    assert "<function=" not in done["answer"]
    assert "I could not find the Send report button." in done["answer"]
    assert "SPA stopped here and did not do the step above." in done["answer"]
    assert done["outcome"] == "unsure"
    assert any(e["kind"] == "markup_in_answer" for e in h.audit.tail())
    assert finished_runs and finished_runs[-1].doubted is True
    trace = build_trace(finished_runs[-1])
    assert trace.completed is False
    assert should_reflect(trace, h.settings).run is False


def test_last_answer_with_only_tool_markup_falls_back_to_code_written_line(harness) -> None:
    def script(messages, tools):
        if not tools:
            return ModelResponse.of_text("<tool_call><function=get_time></function></tool_call>")
        return ModelResponse.of_call("get_time", {})

    h = harness(script)
    h.settings.max_steps = 2
    h.agent.submit("check time")
    done = h.wait_for("task.completed")
    assert "<tool_call>" not in done["answer"]
    assert done["answer"].startswith("SPA stopped before finishing.")
    assert done["outcome"] == "unsure"
    assert any(e["kind"] == "markup_in_answer" for e in h.audit.tail())


def test_the_old_default_of_twelve_steps_moves_up() -> None:
    from spa_core.config import Settings

    assert Settings.from_dict({"max_steps": 12}).max_steps == 50
    assert Settings.from_dict({"max_steps": 20}).max_steps == 20
    assert Settings.from_dict({"max_steps": 999}).max_steps == 200


def test_no_answer_at_the_limit_still_says_why(harness) -> None:
    def script(messages, tools):
        if not tools:
            return ModelResponse.of_text("   ")
        return ModelResponse.of_call("get_time", {})

    h = harness(script)
    h.settings.max_steps = 2
    h.agent.submit("loop forever")
    done = h.wait_for("task.completed")  # SPA's own note is the answer (ADR-0075)
    assert done["answer"].startswith("SPA stopped before finishing.")
    assert "its limit of 2 steps" in done["answer"] and done["outcome"] == "unsure"
