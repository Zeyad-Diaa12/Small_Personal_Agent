"""The prompt's note on SPA's browser (ADR-0040): there only while browser use is on."""

from __future__ import annotations

from spa_core.agent.prompt import system_prompt
from spa_core.config import Settings


def test_the_prompt_says_which_way_to_act() -> None:
    """Models of every size mixed up the browser, the app window, screenshots and commands
    (reported 2026-12-05): one short rule names each way (ADR-0042 §6)."""
    full = system_prompt(Settings(browser_use=True, computer_use=True, browser="brave"))
    rule = full[full.index("Which way to act") :]
    assert "SPA's browser (Brave" in rule and "open_url with browser" in rule
    assert "get_window_state" in rule and "get_desktop_state" in rule and "run_command" in rule
    assert "cannot see images" in rule  # this model has no vision
    edge = system_prompt(Settings(browser_use=True, browser="auto"))
    assert "SPA's browser (Microsoft Edge" in edge and "get_desktop_state" not in edge
    plain = system_prompt(Settings())
    assert "Which way to act" in plain and "browser_open" not in plain
    assert len(rule) < 900  # a small model reads every word of it, every request


def test_the_browser_note_is_there_only_when_browser_use_is_on() -> None:
    assert "browser_open" not in system_prompt(Settings())
    note = system_prompt(Settings(browser_use=True))
    assert "browser_open" in note and "<web_page>" in note and "password" in note
