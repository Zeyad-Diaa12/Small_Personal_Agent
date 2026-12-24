"""SPA's own browser window through computer use: the user's saved details stay hidden there
too, and no picture shows them (ADR-0077)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.integrations import cua
from spa_core.integrations.browser.pictures import WHY
from spa_core.integrations.browser.veil import Veil
from spa_core.integrations.cua.own_browser import OwnBrowser
from spa_core.storage.web_profile import WebProfile
from spa_core.tools.base import Tool, ToolFailed, images_of
from spa_model import ToolSpec

from .window_reads import parsed

MAIL = "alex.doe@example.org"
SITE = "https://forms.example.org/"
BROWSER, APP = 700, 42
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
TREE = f"""
- Window "Join {MAIL} - Browser" [actions=[]]
  - [1] Edit "Email" [value="{MAIL}" actions=[set_value]]
  - [2] Edit "First name" [value="Ali" actions=[set_value]]
  - [3] Edit "Phone" [value="(555) 010-0199" actions=[set_value]]
  - [4] Button "Send as {MAIL}" [actions=[invoke]]
  - [5] Button "Delete it all now" [actions=[invoke]]
"""
SCHEMA = {
    "type": "object",
    "properties": {
        "pid": {"type": "integer"}, "window_id": {"type": "integer"},
        "element_token": {"type": "string"}, "include_screenshot": {"type": "boolean"},
        "x1": {"type": "integer"}, "script": {"type": "string"},
    },
}  # fmt: skip


class Session:
    """What computer use asks of the browser: whether it runs, whose window, what it shows."""

    running = True
    process: int | None = BROWSER

    def pid(self) -> int | None:
        return self.process


class Desk:
    def __init__(self) -> None:
        profile = WebProfile({"email": MAIL, "phone": "+1 555 010 0199"}, {}, "r")
        self.veil = Veil(lambda: profile)
        self.veil.filling("e:1", "given_name", "Ali", SITE)
        self.veil.filling("e:2", "Reason", "Delete it all now", SITE)
        self.session = Session()
        self.showing = [True]
        self.asked = 0
        own = OwnBrowser(self.veil, self.session, shows=self.shows)
        self.driver = cua.CuaDriver(
            Path("cua-driver.exe"), run=lambda args: "", settle=0, vision=lambda: True, browser=own
        )
        self.tree = TREE

    def shows(self) -> bool:
        self.asked += 1
        return self.showing[min(self.asked, len(self.showing)) - 1]

    def tool(self, name: str) -> Tool:
        def run(args: dict[str, Any]) -> str:
            if name == "press_key":
                raise ToolFailed(f"No key for {MAIL}", target=MAIL)
            size = {"screenshot_width": 10, "screenshot_height": 10}
            structured = {"snapshot_id": "s1", **size, **parsed(self.tree), **args}
            if name != "get_window_state":
                structured = {"title": MAIL}
            shot = [{"mime": "image/png", "data": PNG}]
            return json.dumps({"text": self.tree, "structured": structured, "images": shot})

        tool = self.driver.adapt(
            Tool(ToolSpec(f"computer__{name}", "x", SCHEMA), risk="unknown", run=run)
        )
        assert tool is not None
        return tool

    def do(self, name: str, **args: Any) -> str:
        return self.tool(name).run(args)


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> Desk:
    monkeypatch.setattr("spa_core.integrations.private_windows.private_on_screen", lambda: None)
    monkeypatch.setattr("spa_core.integrations.cua.own_browser.owner_of", lambda window: None)
    # The marks need a real picture; what matters here is whether there is one.
    monkeypatch.setattr(cua.CuaDriver, "_marked", lambda self, args, state, images: images)
    return Desk()


def test_a_read_of_the_browsers_window_names_the_details_only(desk: Desk) -> None:
    out = desk.do("get_window_state", pid=BROWSER, window_id=1)
    assert MAIL not in out and "Ali" not in out and "0199" not in out
    assert "(your email)" in out and "(your given name)" in out and "(your phone)" in out
    again = desk.do("get_window_state", pid=BROWSER, window_id=1, query=MAIL)
    assert "alex.doe" not in again


def test_another_apps_window_is_read_as_it_is(desk: Desk) -> None:
    out = desk.do("get_window_state", pid=APP, window_id=2, include_screenshot=True)
    assert MAIL in out and images_of(out) and desk.asked == 0


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("get_window_state", {"pid": BROWSER, "window_id": 1, "include_screenshot": True}),
        ("zoom", {"pid": BROWSER, "window_id": 1, "x1": 0}),
        ("get_desktop_state", {}),
        ("run_script", {"script": "x"}),
    ],
)
def test_no_picture_while_the_browser_shows_a_detail(desk: Desk, name: str, args: dict) -> None:
    out = desk.do(name, **args)
    assert not images_of(out) and WHY in out and MAIL not in out
    desk.showing = [False]
    assert images_of(desk.do(name, **args))


@pytest.mark.parametrize("showing", [[True, False], [False, True]])
def test_a_detail_that_comes_or_goes_around_the_picture_counts(desk: Desk, showing) -> None:
    desk.showing = showing
    assert not images_of(desk.do("get_desktop_state"))


def test_not_knowing_whose_window_it_is_hides_too(desk: Desk) -> None:
    desk.session.process = None
    out = desk.do("get_window_state", pid=APP, window_id=2, include_screenshot=True)
    assert MAIL not in out and not images_of(out)
    desk.session.running = False
    assert MAIL in desk.do("get_window_state", pid=APP, window_id=2)


def test_what_a_click_would_send_and_its_errors_hold_no_detail(desk: Desk) -> None:
    desk.do("get_window_state", pid=BROWSER, window_id=1)
    click = desk.tool("click")
    assert click.prepare is not None
    ready = click.prepare({"pid": BROWSER, "window_id": 1, "element_index": 4})
    assert MAIL not in repr(ready) and "Ali" not in repr(ready) and "0199" not in repr(ready)
    with pytest.raises(ToolFailed) as failed:
        desk.do("press_key", pid=BROWSER, window_id=1, key="a")
    assert MAIL not in f"{failed.value} {failed.value.target}"


def test_the_name_of_a_detail_is_not_typed_into_any_app(desk: Desk) -> None:
    desk.do("get_window_state", pid=APP, window_id=2)
    with pytest.raises(ToolFailed, match="only the name"):
        desk.do("type_text", pid=APP, window_id=2, text="(your email)")
    with pytest.raises(ToolFailed, match="only the name"):
        desk.do("set_value", pid=APP, window_id=2, fields={"Email": "(your phone)"})
    own = desk.driver.browser
    assert own is not None
    steps = [{"tool": "set_value", "args": {"value": "(your email)"}}]
    with pytest.raises(ToolFailed, match="only the name"):
        own.tool("run_steps", lambda args: "ran", lambda: None)({"steps": steps})


def test_a_hidden_name_is_still_judged_as_what_it_does(desk: Desk) -> None:
    out = desk.do("get_window_state", pid=BROWSER, window_id=1)
    assert "Delete it all now" not in out and "(your Reason)" in out
    click = desk.tool("click")
    assert click.prepare is not None
    ready = click.prepare({"pid": BROWSER, "window_id": 1, "element_index": 5})
    assert ready["_commit"] == "delete"
