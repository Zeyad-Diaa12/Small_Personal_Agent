"""What the system prompt says about choosing for the user (ADR-0053)."""

from __future__ import annotations

from spa_core.agent.prompt import system_prompt
from spa_core.config import Settings


def test_the_prompt_says_to_look_before_asking() -> None:
    prompt = system_prompt(Settings())
    assert "Never pick" not in prompt
    assert "look first" in prompt
    assert "only one" in prompt and "several" in prompt
    assert "before sending, deleting or spending" in prompt


def test_the_rule_about_commands_is_written_once() -> None:
    for settings in (Settings(), Settings(computer_use=True, browser_use=True)):
        assert system_prompt(settings).count("run_command only when") == 1
