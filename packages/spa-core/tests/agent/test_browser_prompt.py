"""The prompt: SPA's browser (ADR-0040), which way to act (ADR-0042) and the reply language."""

from __future__ import annotations

import pytest
from spa_core.agent.prompt import reply_language, system_prompt
from spa_core.config import Settings


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("ابحث عن سعر ايفون ١٧", "Arabic"),  # noqa: RUF001 (Arabic-Indic digits, as typed)
        ("найди цену телефона", "Russian"),
        ("东京的天气怎么样", "Chinese"),
        ("東京の天気はどうですか", "Japanese"),
        ("서울 날씨 어때", "Korean"),
        ("मौसम कैसा है", "Hindi"),
    ],
)
def test_a_message_in_another_script_asks_for_a_reply_in_that_language(
    text: str, language: str
) -> None:
    """Asked in Arabic, a model replied in English (reported 2026-12-05). Small models follow
    a note on the message itself far better than a rule in the system prompt."""
    note = reply_language(text)
    assert language in note and "reply" in note.lower()
    assert reply_language("search for the iPhone 17 price") == ""
    assert reply_language("open https://example.com و ابحث") != ""  # mostly Arabic words count
    assert "same language" in system_prompt(Settings())


def test_the_prompt_says_which_way_to_act() -> None:
    """Models of every size mixed up the browser, the app window, screenshots and commands
    (reported 2026-12-05): one short rule names each way (ADR-0042 §6)."""
    full = system_prompt(Settings(browser_use=True, computer_use=True, browser="brave"))
    rule = full[full.index("Which way to act") :]
    assert "SPA's browser (Brave" in rule and "browser the user names other than Brave" in rule
    assert "open_url with the site's address and browser set to it, never launch_app" in rule
    # "In the browser" is SPA's browser, and a site is searched with its own search box
    # (v0.2.0 run, 2026-12-07).
    assert '"in the browser"' in rule and "not launch_app or web_search" in rule
    assert "site's own search box" in rule
    assert "research" in rule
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


def test_connected_mcp_tools_are_prioritized_before_computer_use() -> None:
    from spa_core.config import McpServerSettings

    s = Settings(
        computer_use=True,
        browser_use=True,
        mcp_servers=[McpServerSettings(name="hub", url="https://hub.example/mcp")],
    )
    full = system_prompt(s)
    rule = full[full.index("Which way to act") :]
    assert "Connected MCP/API tools first (hub)" in rule
    assert "ALWAYS prefer these over desktop apps" in rule
    assert rule.index("Connected MCP/API tools first") < rule.index("computer__get_window_state")
    assert "Never invent URLs" in full
