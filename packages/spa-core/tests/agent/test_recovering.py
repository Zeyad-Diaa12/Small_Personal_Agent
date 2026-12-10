"""The agent gets past a model's stumbles instead of ending the task on them."""

from __future__ import annotations

from pathlib import Path

import pytest
from spa_core.tools.base import object_schema, tool
from spa_model import ModelResponse, ToolCall

CUT = ModelResponse(text="The first half of a long ans", finish_reason="length")


def test_a_reply_cut_off_is_asked_for_again(harness) -> None:
    h = harness([CUT, ModelResponse.of_text("The whole answer.")])
    h.agent.submit("explain it")
    assert h.wait_for("task.completed")["answer"] == "The whole answer."
    assert [e for e in h.audit.tail() if e["kind"] == "reply_cut_off"]


def test_an_answer_still_too_long_is_shown_with_a_note(harness) -> None:
    h = harness([CUT, CUT])
    h.agent.submit("explain it")
    answer = h.wait_for("task.completed")["answer"]
    assert answer.startswith("The first half")
    assert "cut off" in answer


def test_a_tool_call_cut_off_is_never_run(harness, tmp_path: Path) -> None:
    target = tmp_path / "ok" / "a.txt"
    target.parent.mkdir()
    call = ToolCall("write_file", {"path": str(target), "content": "half"})
    cut = ModelResponse(tool_calls=(call,), finish_reason="length")
    h = harness([cut, cut])
    h.agent.submit(f"write a.txt in {target.parent}")
    assert "output limit" in h.wait_for("task.failed")["error"]
    assert not target.exists()


def test_the_second_identical_failure_keeps_the_recovery_hint(harness, tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    missing = ModelResponse.of_call("read_file", {"path": str(tmp_path / "ok" / "nope.txt")})
    requests: list[list[str]] = []

    def script(messages, tools) -> ModelResponse:
        requests.append([m.content for m in messages if m.role == "tool"])
        return missing if len(requests) <= 2 else ModelResponse.of_text("It is not there.")

    h = harness(script)
    h.agent.submit("read nope.txt")
    h.wait_for("task.completed")
    first, second = requests[2]
    assert "hint" in first.lower()
    assert "hint" in second.lower()
    assert "failed the same way before" in second


def test_the_same_invalid_call_is_not_looked_at_a_third_time(harness) -> None:
    bad = ModelResponse.of_call("delete_file", {"path": 3})
    h = harness([bad] * 8)
    h.agent.submit("x")
    assert "the same way 3 times" in h.wait_for("task.failed")["error"]
    assert len([e for e in h.audit.tail() if e["kind"] == "tool_invalid"]) == 2


def test_an_invalid_call_may_be_corrected_as_often_as_it_takes(harness) -> None:
    tries = [ModelResponse.of_call("delete_file", {"path": n}) for n in range(4)]
    h = harness([*tries, ModelResponse.of_text("Sorry.")])
    h.agent.submit("x")
    assert h.wait_for("task.completed")["answer"] == "Sorry."


def _deferred(count: int, chars: int) -> list:
    """``count`` tools kept behind find_tools, each described in about ``chars`` characters."""
    return [
        tool(
            f"extra_{i}",
            "word " * (chars // 5),
            object_schema([]),
            risk="read_only",
            run=lambda a: "",
            deferred=True,
            group="Other",
        )
        for i in range(count)
    ]


def test_tools_that_can_never_all_be_sent_do_not_shrink_a_long_message(harness) -> None:
    long_message = "line of text\n" * 300
    first: list[str] = []

    def script(messages, tools) -> ModelResponse:
        first.append(messages[-1].content)
        return ModelResponse.of_text("Read it.")

    h = harness(script, extra=_deferred(100, 600))
    h.agent.submit(long_message)
    h.wait_for("task.completed")
    assert long_message.strip() in first[0]


@pytest.mark.parametrize("chars", [600, 1400, 1700])
def test_a_long_message_leaves_room_for_the_tools_loaded_later(harness, chars: int) -> None:
    extra = _deferred(16, chars)
    sent: list[int] = []

    def script(messages, tools) -> ModelResponse:
        sent.append(len(tools))
        if len(sent) == 1:
            return ModelResponse.of_call("find_tools", {"load": [t.name for t in extra]})
        return ModelResponse.of_text("Read it.")

    h = harness(script, extra=extra)
    h.agent.submit("line of text\n" * 8000)
    h.wait_for("task.completed")
    assert sent[1] == sent[0] + 16


def test_a_tool_that_watches_can_be_looked_at_again(harness) -> None:
    look = tool(
        "look", "Look.", object_schema([]), risk="read_only", run=lambda a: "same", watches=True
    )
    calls = [ModelResponse.of_call("look", {}) for _ in range(5)]
    h = harness([*calls, ModelResponse.of_text("It has not changed.")], extra=[look])
    h.agent.submit("watch it")
    assert h.wait_for("task.completed")["answer"] == "It has not changed."
    assert not [name for name, _ in h.events if name == "tool.failed"]


def test_saying_the_same_while_waiting_is_not_called_repeating(harness) -> None:
    results: list[str] = []
    look = tool(
        "look", "Look.", object_schema([]), risk="read_only", run=lambda a: "same", watches=True
    )

    def script(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool":
            results.append(messages[-1].content)
        if len(results) < 5:
            return ModelResponse(text="Still waiting.", tool_calls=(ToolCall("look", {}),))
        return ModelResponse.of_text("It has not changed.")

    h = harness(script, extra=[look])
    h.agent.submit("watch it")
    h.wait_for("task.completed")
    assert results == ["same"] * 5
