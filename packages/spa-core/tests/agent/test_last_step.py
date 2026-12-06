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
        return ModelResponse.of_call("read_file", {"path": str(tmp_path / f"missing-{calls}.txt")})

    h = harness(script)
    assert h.settings.max_steps == 60
    h.agent.submit("read my files")
    done = h.wait_for("task.completed")
    assert "could not read" in done["answer"] and calls == 8
    assert any(e["kind"] == "last_answer" for e in h.audit.tail())


def test_the_old_default_of_twelve_steps_moves_up() -> None:
    from spa_core.config import Settings

    assert Settings.from_dict({"max_steps": 12}).max_steps == 60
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
    failed = h.wait_for("task.failed")
    assert "step budget" in failed["error"]
