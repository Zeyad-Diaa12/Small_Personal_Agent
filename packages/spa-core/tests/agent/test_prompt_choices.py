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


def test_shared_rules_cover_every_surface_and_skip_courtesy_questions() -> None:
    """P1-4 and P2-2: sign-ins, drafting, grounded claims and no trailing help offers."""
    for settings in (
        Settings(),
        Settings(computer_use=True, browser_use=False),
        Settings(computer_use=False, browser_use=True),
        Settings(computer_use=True, browser_use=True),
    ):
        prompt = system_prompt(settings)
        assert "Never type a password, a code or card details in any window" in prompt
        assert (
            "When asked to write a message and the user has not said what it should say" in prompt
        )
        assert "Report counts and states only from what a tool showed in this task" in prompt
        assert "End with the result; do not end by offering more help." in prompt


def test_list_apps_description_matches_its_output() -> None:
    from spa_core.integrations.cua_tools import OFFERS

    assert OFFERS["list_apps"].description == "List running apps with their pid."
    assert "Pass query to find controls by name." in OFFERS["get_window_state"].description
