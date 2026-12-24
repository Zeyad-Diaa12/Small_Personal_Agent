"""What a press in SPA's browser sent, as the browser saw it: a fact on the result, never an
address, a body or a field's value."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import Tool, ToolFailed, is_confirmed, sent_by
from spa_core.tools.builtin.browser import browser_tools


@pytest.fixture
def kit(tmp_path: Path, posting_site) -> Iterator[tuple[BrowserSession, dict, str, list[str]]]:
    session = BrowserSession(tmp_path / "profile", headless=True)
    tools = {t.name: t for t in browser_tools(session, list, lambda: [str(tmp_path)])}
    try:
        yield session, tools, *posting_site
    finally:
        session.close()


def _run(tool: Tool, args: dict[str, Any]) -> str:
    return tool.run(tool.prepare(args))  # as the step executor does it


def _n(result: str, name: str) -> int:
    for line in result.splitlines():
        if f'"{name}"' in line and "[" in line:
            return int(line.split("[", 1)[1].split("]", 1)[0])
    raise AssertionError(f"{name} not in:\n{result}")


def _open(tools: dict, url: str, page: str = "sent.html") -> str:
    return tools["browser_open"].run({"url": f"{url}/{page}"})


def _press(tools: dict, url: str, name: str, page: str = "sent.html") -> str:
    return _run(tools["browser_click"], {"n": _n(_open(tools, url, page), name)})


@pytest.mark.browser
@pytest.mark.parametrize(
    ("page", "name", "sent", "received"),
    [
        ("sent.html", "Hand it in", "submitted", ["note"]),
        ("sent_frame.html", "Hand it in", "submitted", ["note"]),  # another site's frame
        ("sent.html", "Open a copy", "submitted", ["tab"]),  # posts into a new tab
        ("sent.html", "Look up", "", []),  # a form sent by GET
        ("sent.html", "Note it", "requested", ["script"]),  # a script, no form
        ("sent.html", "New message", "", []),
    ],
)
def test_a_click_says_what_it_sent(
    kit, page: str, name: str, sent: str, received: list[str]
) -> None:
    _, tools, url, posted = kit
    result = _press(tools, url, name, page)
    assert (sent_by(result), posted) == (sent, received)


@pytest.mark.browser
@pytest.mark.parametrize(
    ("name", "sent"),
    [
        ("Hand it in", "requested"),  # the site answers 422: it left, but was not accepted
        ("Hand it over", "submitted"),  # taken; only the page after it is missing
        ("Hand it out", "requested"),  # no answer at all
    ],
)
def test_a_form_the_site_did_not_take_is_not_called_submitted(kit, name: str, sent: str) -> None:
    _, tools, url, posted = kit
    try:
        outcome: str | ToolFailed = _press(tools, url, name, "sent_answers.html")
    except ToolFailed as failed:
        outcome = failed
    assert posted, "the form left the page"
    assert sent_by(outcome) == sent


@pytest.mark.browser
def test_enter_in_a_posted_form_says_it_was_submitted(kit) -> None:
    _, tools, url, posted = kit
    n = _n(_open(tools, url), "Name")
    result = _run(tools["browser_type"], {"n": n, "text": "Alex Doe", "submit": True})
    assert (sent_by(result), posted) == ("submitted", ["note"])


@pytest.mark.browser
def test_typing_alone_is_not_a_press(kit) -> None:
    """A field that saves what is typed sends a request, but nothing was pressed."""
    _, tools, url, posted = kit
    n = _n(_open(tools, url), "Draft")
    result = _run(tools["browser_type"], {"n": n, "text": "Hello"})
    assert posted and set(posted) == {"draft"}
    assert sent_by(result) == ""


@pytest.mark.browser
def test_a_list_that_posts_its_form_says_it_was_submitted(kit) -> None:
    _, tools, url, posted = kit
    n = _n(_open(tools, url), "Room")
    result = _run(tools["browser_select"], {"n": n, "option": "Blue room"})
    assert (sent_by(result), posted) == ("submitted", ["choice"])


@pytest.mark.browser
def test_a_confirmed_result_still_says_what_was_sent(kit) -> None:
    _, tools, url, _ = kit
    result = _press(tools, url, "Send")
    assert is_confirmed(result) and sent_by(result) == "submitted"


@pytest.mark.browser
def test_a_refused_press_still_says_what_was_sent(kit) -> None:
    _, tools, url, posted = kit
    with pytest.raises(ToolFailed, match="did not complete") as failed:
        _press(tools, url, "Send now")
    assert (sent_by(failed.value), posted) == ("requested", ["checked"])


@pytest.mark.browser
def test_a_press_whose_page_could_not_be_read_still_says_what_was_sent(
    kit, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, tools, url, _ = kit
    n = _n(_open(tools, url), "Hand it in")

    def gone(*args: object, **kwargs: object) -> None:
        raise Error("Execution context was destroyed")

    monkeypatch.setattr("spa_core.integrations.browser.reader.read", gone)
    with pytest.raises(ToolFailed, match="destroyed") as failed:
        tools["browser_click"].run({"n": n})
    assert sent_by(failed.value) == "submitted"


@pytest.mark.browser
def test_what_another_open_tab_sends_is_not_this_press(kit) -> None:
    session, tools, url, posted = kit
    _open(tools, url)
    hall = session.call(lambda ctx: session.page())
    session.call(lambda ctx: ctx.new_page().goto(f"{url}/beat.html"))
    session.call(lambda ctx: session.select(hall))
    n = _n(tools["browser_read"].run({}), "Tell the other tab")
    result = tools["browser_click"].run({"n": n})
    assert posted == ["beat"]
    assert sent_by(result) == ""
