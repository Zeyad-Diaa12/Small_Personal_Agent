"""Code repairs only what cannot happen twice (ADR-0075): a read that failed in a way it says is
safe is tried once more. Everything else runs once."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError
from spa_core.agent import step_executor
from spa_core.config import McpServerSettings
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import EffectUnknown, Tool, ToolFailed, ToolText, tool
from spa_core.tools.builtin.browser import browser_tools
from spa_model import Image, Message, ModelResponse, ToolCall

ENDS = ("task.completed", "task.failed", "task.cancelled")
ANY = {"type": "object", "properties": {}}
SERVER = McpServerSettings(name="hub", url="https://hub.example/mcp")
TWICE = "[SPA tried this twice.]"


def say(text: str, *calls: ToolCall) -> ModelResponse:
    return ModelResponse(text=text, tool_calls=calls)


def call(name: str, /, **arguments: Any) -> ToolCall:
    return ToolCall(name, arguments, id=f"c_{name}")


def script(*replies: ModelResponse) -> tuple[Callable[..., ModelResponse], list[list[Message]]]:
    """A scripted model and the requests it got."""
    left, requests = list(replies), []

    def answer(messages: Sequence[Message], tools: Any) -> ModelResponse:
        requests.append(list(messages))
        return left.pop(0)

    return answer, requests


def made(name: str, work: Callable[[dict[str, Any]], Any], **kw: Any) -> Tool:
    return tool(name, f"{name}.", ANY, risk=kw.pop("risk", "read_only"), run=work, **kw)


def flaky(
    name: str = "look", failures: int = 1, said: Exception | None = None, **kw: Any
) -> tuple[Tool, list[dict[str, Any]]]:
    """A read that fails ``failures`` times and then answers, and what it was called with."""
    calls: list[dict[str, Any]] = []

    def run(args: dict[str, Any]) -> str:
        calls.append(dict(args))
        args.clear()  # a second try must get the arguments of the first
        if len(calls) <= failures:
            raise said or ToolFailed(
                "Error: example.org did not answer in time.",
                kind="EXTERNAL_RATE_OR_BLOCK",
                retry="read",
                target="example.org",
            )
        return "The page says hello."

    return made(name, run, **kw), calls


def task(h: Any, on: dict[str, Callable[[dict[str, Any]], object]] | None = None) -> Any:
    """One task to its end: the event that ended it and its run."""
    agent, runs = h.agent, []
    agent._on_task_finished = runs.append

    def emit(method: str, params: dict[str, Any]) -> None:
        h.events.append((method, params))
        if method == "approval.requested":
            agent.respond(params["approval_id"], "approve")
        if act := (on or {}).get(method):
            act(params)

    agent._emit = emit
    agent.submit("check it")
    agent._thread.join(30)
    assert not agent._thread.is_alive(), "the task did not end"
    end = next((m, p) for m, p in reversed(h.events) if m in ENDS)
    return end, runs[-1]


def rows(h: Any, kind: str) -> list[dict[str, Any]]:
    return [r for r in h.audit.tail() if r["kind"] == kind]


def retrying(h: Any) -> list[str]:
    return [
        p["text"]
        for m, p in h.events
        if m == "agent.message" and p.get("intermediate") and p["text"].startswith("Trying again")
    ]


def results(request: list[Message]) -> list[str]:
    return [m.content for m in request if m.role == "tool"]


@pytest.fixture(autouse=True)
def quick_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_executor, "READ_AGAIN_S", 0.0, raising=False)


# ---- a read that failed ------------------------------------------------------------------------
def test_a_read_that_failed_is_tried_once_more(harness: Any) -> None:
    look, calls = flaky()
    answer, requests = script(say("", call("look", url="example.org")), say("It says hello."))
    h = harness(answer, extra=[look])
    (event, _), run = task(h)

    assert event == "task.completed"
    assert calls == [{"url": "example.org"}] * 2
    [result] = results(requests[1])
    assert result.startswith(TWICE) and "The page says hello." in result
    assert retrying(h) == ["Trying again: look did not work the first time."]
    methods = [m for m, _ in h.events]
    assert (
        methods.index("tool.started")
        < methods.index("agent.message")
        < methods.index("tool.finished")
    )
    assert methods.count("tool.started") == 1 and "tool.failed" not in methods
    [row] = rows(h, "repair")
    assert (row["repair"], row["tool"]) == ("read_again", "look")
    assert run.info["steps"] == 3  # the call, its second try and the answer
    # One call as far as the task is concerned: one trace, one that worked, nothing to learn.
    [trace] = run.steps
    assert trace.ok and not trace.error_category and not run.applied_fixes


def test_a_read_that_fails_twice_is_tried_only_once_more(harness: Any) -> None:
    look, calls = flaky(failures=9)
    answer, requests = script(say("", call("look")), say("I could not read it."))
    h = harness(answer, extra=[look])
    (event, _), run = task(h)

    assert event == "task.completed" and len(calls) == 2
    [result] = results(requests[1])
    assert result.startswith("Error: example.org did not answer in time.")
    assert result.endswith(TWICE)
    assert [t.ok for t in run.steps] == [False]
    assert len(rows(h, "repair")) == 1 and len(rows(h, "tool_result")) == 1


def test_a_long_read_keeps_the_note_when_it_is_cut(harness: Any) -> None:
    calls: list[int] = []

    def long(args: dict[str, Any]) -> str:
        calls.append(1)
        if len(calls) == 1:
            raise ToolFailed("Error: not yet.", retry="read")
        return "word " * 40_000

    answer, requests = script(say("", call("look")), say("Long."))
    h = harness(answer, extra=[made("look", long)])
    task(h)
    [result] = results(requests[1])
    assert result.startswith(TWICE) and "read_more" in result


def test_the_second_try_asks_for_no_second_approval(harness: Any) -> None:
    look, calls = flaky("fetch", risk="sensitive")
    answer, _ = script(say("", call("fetch", url="example.org")), say("Done."))
    h = harness(answer, extra=[look])
    task(h)
    assert [m for m, _ in h.events].count("approval.requested") == 1
    assert calls == [{"url": "example.org"}] * 2


@pytest.mark.parametrize(
    "failure",
    [
        ToolFailed("Error: [4] is gone. Read the page again.", kind="STALE_STATE"),
        ToolFailed("Error: the disk is full."),
        EffectUnknown("Error: the connection timed out.", retry="read"),
    ],
    ids=["old element number", "failed write", "write that may have happened"],
)
def test_what_may_not_be_repeated_runs_once(harness: Any, failure: ToolFailed) -> None:
    act, calls = flaky("act", failures=9, said=failure, risk="sensitive")
    answer, _ = script(say("", call("act")), say("It did not work."))
    h = harness(answer, extra=[act])
    (_, _), run = task(h)
    assert len(calls) == 1 and not rows(h, "repair") and not retrying(h)
    assert run.info["steps"] == 2


def test_a_connected_servers_tool_is_never_tried_again(harness: Any) -> None:
    hub, calls = flaky("hub__look", failures=9, source="mcp:hub", server_identity=SERVER.identity())
    answer, _ = script(say("", call("hub__look")), say("It did not answer."))
    h = harness(answer, extra=[hub])
    h.settings.mcp_servers = [SERVER]
    task(h)
    assert len(calls) == 1 and not rows(h, "repair")


def test_the_step_limit_counts_a_repair(harness: Any) -> None:
    look, calls = flaky()
    answer, requests = script(say("", call("look")), say("Partly done."))
    h = harness(answer, extra=[look])
    h.settings.max_steps = 2
    (event, payload), run = task(h)
    assert event == "task.completed" and payload["end"]["kind"] == "steps"
    assert len(calls) == 2 and len(requests) == 2  # one step and the last answer
    assert run.info["steps"] == 2


def test_no_repair_without_a_step_left(harness: Any) -> None:
    look, calls = flaky()
    answer, _ = script(say("", call("look")), say("Partly done."))
    h = harness(answer, extra=[look])
    h.settings.max_steps = 1
    task(h)
    assert len(calls) == 1 and not rows(h, "repair")


@pytest.mark.parametrize("ending", ["task.cancelled", "time"])
def test_stop_or_the_time_limit_during_the_wait_ends_without_a_second_try(
    harness: Any, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    monkeypatch.setattr(step_executor, "READ_AGAIN_S", 0.4, raising=False)
    look, calls = flaky()
    answer, _ = script(say("", call("look")), say("Partly done."))
    h = harness(answer, extra=[look])

    def end_it(_: dict[str, Any]) -> None:
        def later() -> None:
            if ending == "time":
                h.agent._active_run.deadline = time.monotonic()
            else:
                h.agent.cancel()

        threading.Timer(0.1, later).start()

    (event, payload), _ = task(h, {"agent.message": end_it})
    assert len(calls) == 1
    if ending == "time":
        assert payload["end"]["kind"] == "time"
    else:
        assert event == ending
    assert "tool.failed" in [m for m, _ in h.events]  # the step is over, not left running


def test_the_note_keeps_what_a_tool_text_carries() -> None:
    from spa_core.agent.recovery import tried_twice

    image = Image("image/png", b"x")
    result = ToolText("ok", (image,), confirmed=True, sent="submitted", window=4, entered=True)
    for ok in (True, False):
        noted = tried_twice(result, ok)
        assert isinstance(noted, ToolText)
        assert (noted.images, noted.confirmed, noted.sent, noted.window, noted.entered) == (
            (image,), True, "submitted", 4, True,
        )  # fmt: skip
        assert TWICE in noted and "ok" in noted
    assert tried_twice("plain", True) == f"{TWICE}\nplain"


@pytest.mark.browser
def test_a_page_still_loading_is_read_once_more(
    harness: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_site: str
) -> None:
    session = BrowserSession(tmp_path / "profile", headless=True)
    browser = {t.name: t for t in browser_tools(session, list, list)}
    try:
        browser["browser_open"].run({"url": f"{local_site}/index.html"})
        real, reads = reader.read, []

        def still_loading(*args: Any, **kwargs: Any) -> Any:
            reads.append(1)
            if len(reads) == 1:
                raise PlaywrightError("Execution context was destroyed, because of a navigation.")
            return real(*args, **kwargs)

        monkeypatch.setattr(reader, "read", still_loading)
        answer, requests = script(say("", call("browser_read")), say("Read it."))
        h = harness(answer, extra=[browser["browser_read"]])
        task(h)
        [result] = results(requests[1])
        assert len(reads) == 2 and result.startswith(TWICE) and "Next page" in result
    finally:
        session.close()
