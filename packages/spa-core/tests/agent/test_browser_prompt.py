"""The prompt's note on SPA's browser (ADR-0040): there only while browser use is on."""

from __future__ import annotations

from spa_core.agent.prompt import system_prompt
from spa_core.config import Settings


def test_the_browser_note_is_there_only_when_browser_use_is_on() -> None:
    assert "browser_open" not in system_prompt(Settings())
    note = system_prompt(Settings(browser_use=True))
    assert "browser_open" in note and "<web_page>" in note and "password" in note
