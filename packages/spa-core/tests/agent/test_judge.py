"""The "did it work?" check and the routing guess, asked of the loaded model (ADR-0054)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.agent import judge
from spa_core.tools.base import ToolFailed, object_schema, tool
from spa_model import ModelResponse, ScriptedBackend, ToolCall

UNSURE = "SPA is not sure this is finished"


class Judging(ScriptedBackend):
    """A scripted model that also answers one-letter questions."""

    def __init__(self, script, *, done=(), way=()) -> None:
        super().__init__(script)
        self.done = list(done)  # chance of "done", one per check
        self.way = list(way)  # chances of chat, files, web, app
        self.questions: list[dict] = []

    def choose(self, system: str, user: str, options: int) -> list[float] | None:
        self.questions.append(json.loads(user))
        if options == 2:
            chance = self.done.pop(0)
            return [chance, 1 - chance]
        return self.way


@pytest.fixture(autouse=True)
def _threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(judge.DOUBT_BELOW, "scripted", 0.5)


def _write(path: Path) -> ModelResponse:
    return ModelResponse.of_call("write_file", {"path": str(path), "content": "eggs"})


def _run(harness, backend: Judging, text: str = "save my list", **settings):
    h = harness([])
    h.agent._backend = lambda: backend
    for name, value in settings.items():
        setattr(h.settings, name, value)
    h.agent.submit(text)
    answer = h.wait_for("task.completed", timeout=15)["answer"]
    return h, answer


def _look() -> ModelResponse:
    """A step that changes nothing, so the task may be tried again."""
    return ModelResponse.of_call("get_time", {})


def _file(tmp_path: Path) -> Path:
    (tmp_path / "ok").mkdir(exist_ok=True)
    return tmp_path / "ok" / "list.txt"


def _audited(h, kind: str) -> list[dict]:
    lines = h.audit.path.read_text(encoding="utf-8").splitlines()
    return [r for line in lines if (r := json.loads(line))["kind"] == kind]


def test_a_task_that_worked_is_answered_as_it_is(harness, tmp_path: Path) -> None:
    backend = Judging([_write(_file(tmp_path)), ModelResponse.of_text("Saved.")], done=[0.9])
    h, answer = _run(harness, backend)
    assert answer == "Saved."
    assert [r["doubted"] for r in _audited(h, "outcome_check")] == [False]


def test_the_executor_decides_which_calls_ran_even_if_the_judge_is_optimistic(harness):
    def fail(args):
        raise ToolFailed("Stopped at 'Floor': no field has this name.")

    fill = tool("update", "Update.", object_schema([]), risk="read_only", run=fail)
    batch = ModelResponse(tool_calls=(ToolCall("update", {}), ToolCall("get_time", {})))
    backend = Judging([batch, ModelResponse.of_text("Done.")], done=[0.99])
    h = harness([], extra=[fill])
    h.agent._backend = lambda: backend
    h.agent.submit("update the record")
    result = h.wait_for("task.completed")
    steps = backend.questions[0]["evidence"]["steps"]
    assert [(s["status"], s["ok"]) for s in steps] == [("failed", False), ("skipped", False)]
    assert result["outcome"] == "unsure" and not result["saveable"]


def test_reading_error_text_is_success_and_nested_payloads_are_bounded():
    failed = judge.Step("edit", {}, "refused", "not_run")
    lookup = judge.Step("find_tools", {}, "Found tools.", "ok")
    read = judge.Step("read", {"rows": [{"body": "a" * 4000}]}, "Error log", "ok")
    assert read.record()["ok"] is True and len(str(read.record()["arguments"])) <= 601
    assert judge.unresolved([failed, lookup]) is failed
    assert judge.unresolved([failed, lookup, read]) is None


def test_the_check_sees_what_the_user_typed_the_steps_and_the_files(
    harness, tmp_path: Path
) -> None:
    path = _file(tmp_path)
    backend = Judging([_write(path), ModelResponse.of_text("Saved.")], done=[0.9])
    _run(harness, backend)
    evidence = backend.questions[0]["evidence"]
    assert evidence["request"] == "save my list" and evidence["final_answer"] == "Saved."
    assert evidence["steps"][0]["tool"] == "write_file" and evidence["steps"][0]["ok"] is True
    assert str(path) in json.dumps(evidence["files_changed"]).replace("\\\\", "\\")


def test_a_doubted_task_that_changed_nothing_is_tried_once_more(harness, tmp_path: Path) -> None:
    path = _file(tmp_path)
    script = [_look(), ModelResponse.of_text("Saved."), _write(path), ModelResponse.of_text("Now.")]
    backend = Judging(script, done=[0.1, 0.9])
    h, answer = _run(harness, backend)
    assert answer == "Now." and path.read_text() == "eggs"
    assert [r["retried"] for r in _audited(h, "outcome_check")] == [True, False]
    # SPA's note was for the model: the chat keeps only what was really said.
    history = h.agent._session.history
    assert not any(m.content.startswith(judge.RETRY_START) for m in history)
    assert h.agent._session.said == ["save my list"]
    assert "Saved." not in [m.content for m in history]


def test_it_is_tried_only_once_and_then_says_it_is_not_sure(harness) -> None:
    script = [_look(), ModelResponse.of_text("Saved."), ModelResponse.of_text("Ok.")]
    backend = Judging(script, done=[0.1, 0.1])
    _, answer = _run(harness, backend)
    assert answer.startswith("Ok.") and UNSURE in answer


def test_a_task_that_already_changed_a_file_is_not_tried_again(harness, tmp_path: Path) -> None:
    path = _file(tmp_path)
    backend = Judging([_write(path), ModelResponse.of_text("Saved.")], done=[0.1])
    _, answer = _run(harness, backend)
    assert answer.startswith("Saved.") and UNSURE in answer
    assert len(backend.questions) == 1 and path.read_text() == "eggs"


def test_the_line_is_in_arabic_for_an_arabic_request(harness) -> None:
    script = [_look(), ModelResponse.of_text("تم."), ModelResponse.of_text("تم.")]
    _, answer = _run(harness, Judging(script, done=[0.1, 0.1]), text="احفظ قائمتي")
    assert "غير متأكد" in answer


def test_a_task_that_read_outside_text_is_not_retried(harness) -> None:
    backend = Judging([_look(), ModelResponse.of_text("Saved.")], done=[0.1])
    h = harness([])
    h.agent._backend = lambda: backend
    h.agent._session.tainted = True
    h.settings.approval_mode = "auto"
    h.agent.submit("save my list")
    answer = h.wait_for("task.completed", timeout=15)["answer"]
    assert UNSURE in answer and len(backend.questions) == 1


def test_a_task_that_did_more_than_change_files_is_not_retried(harness, tmp_path: Path) -> None:
    from spa_core.tools.base import object_schema, tool

    ping = tool(
        "ping", "Ping.", object_schema([]), risk="reversible", run=lambda a: "sent",
        side_effects=("external",),
    )  # fmt: skip
    backend = Judging(
        [ModelResponse.of_call("ping", {}), ModelResponse.of_text("Pinged.")], done=[0.1]
    )
    h = harness([], extra=[ping])
    h.agent._backend = lambda: backend
    h.settings.approval_mode = "auto"
    h.agent.submit("ping them")
    assert UNSURE in h.wait_for("task.completed", timeout=15)["answer"]
    assert len(backend.questions) == 1


@pytest.mark.parametrize(
    "script",
    [
        [ModelResponse.of_text("Paris.")],  # no tool was used
        [ModelResponse.of_call("get_time", {}), ModelResponse.of_text("Which city?")],
        # A question followed by its choices does not end with the question mark.
        [_look(), ModelResponse.of_text("Which one?\n- the first\n- the second")],
        [_look(), ModelResponse.of_text("أيهما تقصد؟\n- الأول\n- الثاني")],
    ],
)
def test_chats_and_questions_are_not_checked(harness, script) -> None:
    backend = Judging(script, done=[])
    _run(harness, backend)
    assert backend.questions == []


def test_the_user_can_turn_the_check_off(harness, tmp_path: Path) -> None:
    backend = Judging([_write(_file(tmp_path)), ModelResponse.of_text("Saved.")], done=[])
    _, answer = _run(harness, backend, outcome_check=False)
    assert answer == "Saved." and backend.questions == []


def test_a_model_without_a_measured_threshold_is_not_asked(
    harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(judge.DOUBT_BELOW, "scripted")
    backend = Judging([_write(_file(tmp_path)), ModelResponse.of_text("Saved.")], done=[])
    _, answer = _run(harness, backend)
    assert answer == "Saved." and backend.questions == []


def test_a_model_that_cannot_answer_changes_nothing(harness, tmp_path: Path) -> None:
    h = harness([_write(_file(tmp_path)), ModelResponse.of_text("Saved.")])
    h.agent.submit("save my list")
    assert h.wait_for("task.completed", timeout=15)["answer"] == "Saved."


def test_routing_is_off_unless_turned_on(harness) -> None:
    backend = Judging([ModelResponse.of_text("hi")], way=[0.0, 1.0, 0.0, 0.0])
    _run(harness, backend)
    assert backend.questions == []


def test_the_route_is_a_line_for_the_model_only(harness) -> None:
    seen: list[str] = []

    def script(messages, tools) -> ModelResponse:
        seen.append(messages[-1].content)
        return ModelResponse.of_text("ok")

    backend = Judging(script, way=[0.02, 0.02, 0.94, 0.02])
    h, _ = _run(harness, backend, text="what is new today", routing=True)
    assert "needs the internet" in seen[0]
    # Never the user's words: the permission rules read those.
    assert h.agent._session.said == ["what is new today"]
    assert h.agent._session.history[0].content == "what is new today"


def test_an_unsure_route_adds_nothing(harness) -> None:
    seen: list[str] = []

    def script(messages, tools) -> ModelResponse:
        seen.append(messages[-1].content)
        return ModelResponse.of_text("ok")

    _run(harness, Judging(script, way=[0.4, 0.4, 0.1, 0.1]), routing=True)
    assert "SPA's guess" not in seen[0]
