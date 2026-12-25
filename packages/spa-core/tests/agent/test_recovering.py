"""The agent gets past a model's stumbles instead of ending the task on them."""

from __future__ import annotations

from pathlib import Path

import pytest
from spa_core.agent.learning.trace import build_trace
from spa_core.tools.base import ToolFailed, object_schema, text_param, tool
from spa_model import ModelResponse, ToolCall

CUT = ModelResponse(text="The first half of a long ans", finish_reason="length")


def test_failed_prerequisite_skips_dependent_calls_and_keeps_tool_ids(harness) -> None:
    seen = []

    def script(messages, specs):
        seen.append(messages.copy())
        if len(seen) == 1:
            return ModelResponse(
                tool_calls=(
                    ToolCall("read_file", {"path": 42}),
                    ToolCall("find_app", {"query": "notes"}),
                )
            )
        return ModelResponse.of_text("The path was invalid.")

    h = harness(script)
    h.agent.submit("look up a file")
    h.wait_for("task.completed")
    calls = [c for m in seen[1] for c in m.tool_calls or ()]
    replies = [m for m in seen[1] if m.role == "tool"]
    assert [m.tool_call_id for m in replies] == [c.id for c in calls]
    assert "path (required)" in replies[0].content
    assert "Not run" in replies[1].content and "read_file" in replies[1].content
    assert any(e["kind"] == "tool_skipped" for e in h.audit.tail())


def test_uncertain_click_pauses_the_batch_for_observation(harness) -> None:
    presses = []

    def press(args):
        presses.append(args)
        return "Clicked. Nothing changed in the window."

    button = tool("computer__click", "Press.", object_schema([]), risk="read_only", run=press)
    twice = ModelResponse(tool_calls=(ToolCall(button.name, {}), ToolCall(button.name, {})))
    h = harness([twice, ModelResponse.of_text("The effect is unclear.")], extra=[button])
    h.agent.submit("use the control")
    assert h.wait_for("task.completed")["outcome"] == "unsure"
    assert len(presses) == 1
    assert any(e["kind"] == "tool_skipped" and "Verify" in e["reason"] for e in h.audit.tail())


def test_nested_validation_points_to_the_error_without_executing_guesses(harness):
    schema = {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "mode": {"enum": ["plain", "rich"]},
                    },
                },
            },
        },
    }
    received = []
    update = tool(
        "update", "Update.", schema, risk="read_only", run=lambda a: received.append(a) or "ok"
    )
    h = harness(
        [
            ModelResponse.of_call("update", {"rows": [{"mode": "private-value"}]}),
            ModelResponse.of_call("update", {"rows": [{"mode": "rich"}]}),
            ModelResponse.of_text("Updated."),
        ],
        extra=[update],
    )
    h.agent.submit("change the format")
    assert h.wait_for("task.completed")["outcome"] == "done"
    error = h.wait_for("tool.failed")["preview"]
    assert "$.rows[0].mode" in error and "rich" in error and "private-value" not in error
    assert received == [{"rows": [{"mode": "rich"}]}]


def test_read_can_verify_a_change_after_previously_identical_results(harness, tmp_path):
    path = tmp_path / "ok" / "note.txt"
    path.parent.mkdir()
    path.write_text("first")
    read = ModelResponse.of_call("read_file", {"path": str(path)})

    def append(args):
        with path.open("a") as note:
            note.write("second")
        return "appended"

    update = tool("append", "Append.", object_schema([]), risk="sensitive", run=append)
    write = ModelResponse.of_call("append", {})
    h = harness([read, read, write, read, ModelResponse.of_text("Verified.")], extra=[update])
    h.agent.submit("update my note and verify it")
    request = h.wait_for("approval.requested")
    h.agent.respond(request["approval_id"], "approve")
    assert h.wait_for("task.completed")["outcome"] == "done"
    results = [
        e["preview"] for m, e in h.events if m == "tool.finished" and e["tool"] == "read_file"
    ]
    assert len(results) == 3 and "second" in results[-1]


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
    assert "the same way 3 times" in h.wait_for("task.completed")["answer"]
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


@pytest.mark.parametrize("chars", [600, 1400, 1600])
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


def test_a_step_keeps_the_kind_its_tool_gave(harness) -> None:
    def busy(_args):
        raise ToolFailed("Error: the request timed out.", kind="NOT_FOUND", target="report")

    look = tool("look_up", "Look.", object_schema([]), risk="read_only", run=busy)
    h = harness(
        [ModelResponse.of_call("look_up", {}), ModelResponse.of_text("Not there.")], extra=[look]
    )
    h.agent.submit("find the report")
    h.wait_for("task.completed")
    step = h.agent._last_run.steps[-1]
    assert not step.ok and step.error_category == "NOT_FOUND"
    assert step.error_signature.startswith("look_up:NOT_FOUND:")
    assert build_trace(h.agent._last_run).steps[-1].error_category == "NOT_FOUND"


def test_a_failed_check_is_a_verification_failure_whatever_was_printed(harness, tmp_path):
    path = tmp_path / "ok" / "note.txt"
    fake = tool(
        "write_file",
        "Write.",
        object_schema(["path"], path=text_param("Path.")),
        risk="read_only",
        run=lambda _a: "Saved.\n[stopped after 5 seconds]",
    )
    h = harness(
        [ModelResponse.of_call("write_file", {"path": str(path)}), ModelResponse.of_text("No.")],
        extra=[fake],
    )
    h.agent.submit("save a note")
    h.wait_for("task.completed")
    assert h.agent._last_run.steps[-1].error_category == "VERIFICATION_FAILED"
