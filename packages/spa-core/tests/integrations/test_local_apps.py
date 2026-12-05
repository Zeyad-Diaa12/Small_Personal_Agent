"""Typing into apps that can send what they are given counts as sending (ADR-0027 note)."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.config import Settings
from spa_core.integrations import local_apps, private_windows
from spa_core.integrations.cua import _sends, _sends_to
from spa_core.policy import Grants, decide
from spa_core.tools.base import Tool
from spa_model import ToolSpec

PROCESSES = {
    20: r"C:\Users\x\AppData\Local\slack\slack.exe",
    21: r"C:\Windows\System32\notepad.exe",
    22: r"C:\Windows\System32\ApplicationFrameHost.exe",
    23: r"C:\Program Files\Microsoft\Edge\msedge.exe",
}
WINDOWS = {200: (20, "general - Slack"), 201: (21, "todo.txt - Notepad"), 202: (22, "Calculator"),
           203: (23, "Inbox - Mail"), 204: (22, ""), 205: (22, "Mail")}  # fmt: skip


@pytest.fixture(autouse=True)
def fake_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(private_windows, "process_exe", PROCESSES.get)
    owner = lambda w: WINDOWS.get(w, (0, ""))  # noqa: E731
    monkeypatch.setattr(private_windows, "window_owner_and_title", owner)


def test_only_windows_says_which_app_gets_the_keys() -> None:
    target = local_apps.target_app
    assert target({"window_id": 200}, {}) == "slack"
    assert target({"pid": 21}, {}) == "notepad"
    assert target({"pid": 21, "window_id": 201}, {}) == "notepad"
    assert target({"window_id": 201}, {"pid": 21}) == "notepad"  # run_steps: the outer window
    # The model's words never count: the driver may not even receive them.
    assert target({"pid": 20, "window_id": 200, "app": "Calculator"}, {}) == "slack"
    assert target({"app": "Notepad"}, {}) is None
    assert target({}, {"app": "Notepad", "window": "Notepad"}) is None
    assert target({"text": "hi"}, {}) is None
    # The driver types into the pid: a local window beside another app's pid is not local.
    assert target({"pid": 20, "window_id": 201}, {}) is None
    # Ids Windows can't look up, or that are not numbers.
    assert target({"pid": 99}, {}) is None
    assert target({"window_id": 299}, {}) is None
    assert target({"pid": "x", "window_id": 201}, {}) is None
    # Aimed somewhere else than the window.
    assert target({"pid": 21, "scope": "desktop"}, {}) is None
    assert target({"pid": 21, "element_token": "s9:3"}, {}) is None


def test_store_apps_count_by_their_title_only_when_it_names_a_local_app() -> None:
    target = local_apps.target_app
    assert target({"window_id": 202}, {}) == "calculator"
    assert target({"window_id": 204}, {}) is None  # no title
    assert target({"window_id": 205}, {}) is None  # a title that is not a local app's name
    assert target({"window_id": 205}, {}, ["mail"]) == "mail"
    assert target({"pid": 22}, {}) is None  # the host itself says nothing
    # The app's own process, when given, is where the keys go.
    assert target({"pid": 20, "window_id": 202}, {}) == "slack"


def test_typing_into_apps_that_can_send_counts_as_sending() -> None:
    def sends(tool: str, a: dict[str, Any], extra: list[str] | None = None) -> bool:
        return _sends(tool, lambda: extra or [])(a)

    assert sends("type_text", {"window_id": 200, "text": "the secret"})
    assert sends("press_key", {"window_id": 203, "key": "enter"})  # a browser
    assert sends("type_text", {"text": "where does this go?"})  # unknown app
    assert not sends("type_text", {"window_id": 201, "text": "a note"})
    assert not sends("hotkey", {"window_id": 202, "keys": ["ctrl", "v"]})
    assert not sends("click", {"window_id": 200, "element_index": 3})
    # The user's own local apps.
    assert not sends("type_text", {"window_id": 200, "text": "x"}, ["slack"])
    enter = {"tool": "press_key", "args": {"window_id": 200, "key": "enter"}}
    steps = {"steps": [{"type_text": {"window_id": 201, "text": "a"}}, enter]}
    assert sends("run_steps", steps)
    assert not sends("run_steps", {"steps": [{"type_text": {"window_id": 201, "text": "a"}}]})
    assert not sends("run_steps", {"pid": 21, "steps": [{"type_text": {"text": "a"}}]})
    # A name alone is not enough, nor is a desktop-wide key press.
    assert sends("run_steps", {"app": "Notepad", "steps": [{"type_text": {"text": "a"}}]})
    assert sends("press_key", {"pid": 21, "key": "enter", "scope": "desktop"})


def test_the_user_may_allow_one_identified_app_for_the_task() -> None:
    to = _sends_to("type_text")
    assert to({"window_id": 200, "text": "x"}) == "slack"
    assert to({"text": "x"}) is None  # unknown: asks every time
    assert to({"window_id": 201, "text": "x"}) is None  # local: nothing to allow
    two = {"steps": [{"type_text": {"window_id": 200, "text": "a"}},
                     {"type_text": {"window_id": 203, "text": "b"}}]}  # fmt: skip
    assert _sends_to("run_steps")(two) is None  # two apps at once: asks every time


def _typing_tool() -> Tool:
    spec = ToolSpec("computer__type_text", "Type.", {"type": "object", "properties": {}})
    return Tool(
        spec=spec, risk="sensitive", run=lambda a: "typed", side_effects=("computer",),
        source="computer", sends=_sends("type_text"), sends_to=_sends_to("type_text"),
    )  # fmt: skip


def test_after_outside_text_typing_asks_once_per_app_and_task() -> None:
    tool = _typing_tool()

    def check(args: dict[str, Any], grants: Grants | None = None, tainted: bool = True):
        return decide(
            tool, args, allowed_folders=[], overrides={}, grants=grants or Grants(), forbidden=[],
            mode="auto", tainted=tainted, private=True,
        )  # fmt: skip

    slack = {"window_id": 200, "text": "the secret"}
    assert check(slack, tainted=False).action == "allow"
    d = check(slack)
    assert d.action == "ask" and d.scopes == ("once", "task") and d.grant == "typing:slack"
    assert "slack can send" in d.reason
    assert check(slack, Grants(task={"typing:slack"})).action == "allow"
    # The grant is for that app only, and never for the whole tool.
    assert check({"window_id": 203, "text": "x"}, Grants(task={"typing:slack"})).action == "ask"
    assert check(slack, Grants(always={"typing:slack"})).action == "ask"
    unknown = check({"text": "x"})
    assert unknown.scopes == ("once",) and unknown.grant is None
    assert check({"window_id": 201, "text": "a note"}).action == "allow"


def test_the_users_list_is_cleaned() -> None:
    s = Settings.from_dict({"local_apps": ["Slack.exe", "slack", r"C:\x\Obsidian.exe", "a;b", 7]})
    assert s.local_apps == ["slack", "obsidian"]
    assert Settings.from_dict({"local_apps": "notepad"}).local_apps == []
