"""SPA says "sent" and "not sent" from what a press did, never from the button's label."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.agent import judge
from spa_core.agent.state import StepTrace
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import ToolFailed, ToolText, object_schema, tool
from spa_core.tools.builtin.browser import browser_tools
from spa_model import Message, ModelResponse

ASKED = "send the form for Alex Doe"
CLAIM = "The form was submitted."
NO_SIGN = (
    "SPA saw no sign that anything was sent, submitted, paid or ordered in this task, so check "
    "before relying on this answer or doing it again."
)
MAY_HAVE = "May have happened, so check before doing it again: browser_click."
UNCONFIRMED = "SPA could not confirm that this was sent. Check before doing it again."
CLICK_MANUAL = [("browser_open", "ask"), ("browser_click", "ask")]
CLICK_AUTO = [("browser_open", "allow"), ("browser_click", "allow")]


@pytest.fixture
def web(tmp_path: Path) -> Iterator[list[Any]]:
    session = BrowserSession(tmp_path / "profile", headless=True)
    try:
        yield browser_tools(session, list, lambda: [str(tmp_path / "ok")])
    finally:
        session.close()


def _number(messages: list[Message], name: str) -> int:
    result = [str(m.content) for m in messages if m.role == "tool"][-1]
    line = next(x for x in result.splitlines() if f'"{name}"' in x and "[" in x)
    return int(line.split("[", 1)[1].split("]", 1)[0])


def _finish(h: Any) -> str:
    """Approve whatever is asked until the task ends; its answer."""
    answered: set[str] = set()
    end = time.monotonic() + 180  # starting headless Chromium can be slow on a busy machine
    while time.monotonic() < end:
        for method, params in list(h.events):
            if method == "approval.requested" and params["approval_id"] not in answered:
                answered.add(params["approval_id"])
                h.agent.respond(params["approval_id"], "approve")
            if method == "task.failed":
                raise AssertionError(params.get("error"))
            if method == "task.completed":
                return str(params["answer"])
        time.sleep(0.02)
    raise AssertionError(h.methods())


def _press_and_claim(harness, web, url: str, page: str, name: str, mode: str):
    """A task that opens ``page``, presses the control named ``name`` and says it is sent.
    Returns the harness, the answer the user got and how often the model was asked."""
    replies: list[int] = []

    def script(messages, tools):
        replies.append(1)
        done = sum(m.role == "tool" for m in messages)
        if done == 0:
            return ModelResponse.of_call("browser_open", {"url": f"{url}/{page}"})
        if done == 1:
            return ModelResponse.of_call("browser_click", {"n": _number(messages, name)})
        return ModelResponse.of_text(CLAIM)

    h = harness(script, extra=web)
    h.settings.approval_mode = mode
    h.agent.submit(ASKED)
    return h, _finish(h), len(replies)


def _checked(h: Any) -> list[tuple[str, str]]:
    return [(e["tool"], e["decision"]) for e in h.audit.tail() if e["kind"] == "tool_check"]


def _claim_round(h: Any) -> bool:
    return any(e["kind"] == "claim_unbacked" for e in h.audit.tail())


CASES = [
    pytest.param("sent.html", "Hand it in", id="post-form"),
    pytest.param("sent.html", "Look up", id="search-form"),
    pytest.param("sent.html", "Note it", id="script-post"),
    pytest.param("sent.html", "New message", id="blank-editor"),
    pytest.param("sent_frame.html", "Hand it in", id="framed-form"),
]


def _sent_in_log(h: Any) -> list[str]:
    return [e["sent"] for e in h.audit.tail() if "sent" in e]


def _outcome(h: Any) -> tuple[bool, bool]:
    """Whether the last step committed, and whether it may have sent."""
    step = h.agent._last_run.steps[-1]
    return step.commit, step.may_have_sent


@pytest.mark.browser
@pytest.mark.parametrize("page", ["sent.html", "sent_frame.html"])
def test_a_form_posted_by_any_button_is_sent_once_and_not_doubted(
    harness, web, posting_site, page: str
) -> None:
    """The button's label is in no word list: the browser saw the form go, so the model is not
    asked to go on (which is what submits it again) and nothing is added to its answer."""
    url, posted = posting_site
    h, answer, replies = _press_and_claim(harness, web, url, page, "Hand it in", "auto")
    assert posted == ["note"]
    assert (answer, replies) == (CLAIM, 3)
    assert _outcome(h) == (True, False) and not _claim_round(h)
    assert _sent_in_log(h) == ["submitted"]


@pytest.mark.browser
@pytest.mark.parametrize("name", ["Look up", "New message"])
def test_a_press_that_posts_nothing_leaves_the_claim_to_be_checked(
    harness, web, posting_site, name: str
) -> None:
    """A search (a form sent by GET) and a button that only opens a blank editor: the model is
    told once what SPA saw, and an answer that still says so starts with it."""
    url, posted = posting_site
    h, answer, replies = _press_and_claim(harness, web, url, "sent.html", name, "auto")
    assert posted == []
    assert _outcome(h) == (False, False) and _claim_round(h)
    assert (answer, replies) == (f"{NO_SIGN}\n\n{CLAIM}", 4)
    assert _sent_in_log(h) == []


@pytest.mark.browser
@pytest.mark.parametrize(
    ("name", "suffix", "asked"),
    [
        ("Note it", "", 3),
        # Nothing on the page changed, so the model is told to read it, not to act (ADR-0070).
        ("Log it", f"{judge.unsure(ASKED)}\n\n{MAY_HAVE}", 4),
    ],
)
def test_a_script_post_may_have_sent_so_the_claim_is_not_sent_back(
    harness, web, posting_site, name: str, suffix: str, asked: int
) -> None:
    url, posted = posting_site
    h, answer, replies = _press_and_claim(harness, web, url, "sent.html", name, "auto")
    assert posted == ["script"]
    assert _outcome(h) == (False, True) and not _claim_round(h)
    assert (answer, replies) == (f"{UNCONFIRMED}\n\n{CLAIM}{suffix}", asked)
    assert _sent_in_log(h) == ["requested"]


def test_a_press_that_posted_and_then_failed_may_have_sent(harness) -> None:
    """The step failed, but the form had already left the page: trying again could repeat it."""

    def press(args: dict) -> str:
        failure = ToolFailed("Error: the page stopped answering.")
        failure.sent = "submitted"
        raise failure

    replies = iter([ModelResponse.of_call("press_it", {})])
    h = harness(
        lambda messages, tools: next(replies, ModelResponse.of_text(CLAIM)),
        extra=[tool("press_it", "Press it.", object_schema([]), risk="read_only", run=press)],
    )
    h.agent.submit(ASKED)
    assert h.wait_for("task.completed")["answer"] == f"{UNCONFIRMED}\n\n{CLAIM}"
    assert not h.agent._last_run.steps[-1].ok
    assert _outcome(h) == (True, True) and not _claim_round(h)


@pytest.mark.parametrize(("sent", "asked"), [("", 3), ("requested", 2)])
def test_a_question_after_something_may_have_been_sent_reaches_the_user(
    harness, sent: str, asked: int
) -> None:
    """SPA answers a needless question for the user and lets the model go on, but not once
    something may have left: going on could send it again."""
    replies: list[int] = []

    def script(messages, tools):
        replies.append(1)
        if len(replies) == 1:
            return ModelResponse.of_call("press_it", {})
        return ModelResponse.of_text("Which title would you like?")

    press = tool(
        "press_it", "Press it.", object_schema([]), risk="read_only",
        run=lambda args: ToolText("Pressed.", sent=sent),
    )  # fmt: skip
    h = harness(script, extra=[press])
    h.settings.approval_mode = "auto"
    h.agent.submit("Write a short note about the hall and post it. You choose the wording.")
    assert h.wait_for("task.completed")["answer"].startswith("Which title would you like?")
    assert len(replies) == asked


@pytest.mark.parametrize(
    ("may_have_sent", "request_text", "answer", "warning"),
    [
        (False, ASKED, CLAIM, NO_SIGN),
        (True, ASKED, CLAIM, UNCONFIRMED),
        (
            False,
            "ارسل النموذج",
            "تم إرسال النموذج.",
            "لم ير SPA أي علامة على إرسال أو تقديم أو دفع أو طلب أي شيء في هذه المهمة، "
            "فتحقق قبل الاعتماد على هذا الرد أو تكرار الأمر.",
        ),
        (
            True,
            "ارسل النموذج",
            "تم إرسال النموذج.",
            "لم يتمكن SPA من تأكيد إرسال هذا. تحقق قبل تكرار الأمر.",
        ),
    ],
)
def test_the_warning_says_what_spa_saw(
    may_have_sent: bool, request_text: str, answer: str, warning: str
) -> None:
    step = StepTrace("browser_click", "", ok=True, may_have_sent=may_have_sent)
    run: Any = SimpleNamespace(steps=[step])
    assert judge.with_claim_warning(run, request_text, answer) == f"{warning}\n\n{answer}"
    hook = judge.finish_hook(run, [], (), request_text, answer, set())
    assert hook == (None if may_have_sent else ("claim_unbacked", judge.CLAIM_NOTE))


def test_the_note_to_the_model_says_what_spa_saw() -> None:
    assert judge.CLAIM_NOTE.startswith(
        f"{judge.RETRY_START} SPA saw no sign that anything was sent, submitted, paid or ordered"
    )


@pytest.mark.browser
@pytest.mark.parametrize(("page", "name"), CASES)
@pytest.mark.parametrize(("mode", "expected"), [("manual", CLICK_MANUAL), ("auto", CLICK_AUTO)])
def test_what_is_asked_first_does_not_change(
    harness, web, posting_site, page: str, name: str, mode: str, expected: list
) -> None:
    """What a press did is noted after it ran, so it can't change whether it needed approval."""
    h, _, _ = _press_and_claim(harness, web, posting_site[0], page, name, mode)
    assert _checked(h) == expected
    cards = [p["tool"] for m, p in h.events if m == "approval.requested"]
    assert cards == [tool for tool, decision in expected if decision == "ask"]
