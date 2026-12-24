"""Tests for the ordered policy rule pipeline and rule-name attribution."""

from __future__ import annotations

from pathlib import Path

from spa_core.policy import RULES, Grants
from spa_core.policy.rules import decide_manual_mode


def test_rules_end_with_manual_mode_catchall() -> None:
    assert RULES[-1] is decide_manual_mode


def test_decisions_record_which_rule_fired(check, tools, tmp_path: Path) -> None:
    listed = check(tools["list_files"], {"path": str(tmp_path)}, allowed=[tmp_path])
    assert listed.rule == "decide_manual_mode"

    denied = check(tools["read_file"], {"path": str(Path.home() / ".ssh" / "id_rsa")})
    assert denied.action == "deny"
    assert denied.rule == "deny_secrets_and_own_data"

    existing = tmp_path / "f.txt"
    existing.write_text("old")
    overwrite = check(
        tools["write_file"], {"path": str(existing), "content": "new"}, allowed=[tmp_path]
    )
    assert overwrite.action == "ask"
    assert overwrite.rule == "ask_destructive"

    mem = check(tools["remember"], {"text": "prefers tea"}, tainted=True)
    assert mem.action == "ask"
    assert mem.rule == "decide_memory_writes"

    auto = check(
        tools["fetch_url"],
        {"url": "https://example.com"},
        mode="auto",
        grants=Grants(),
    )
    assert auto.action == "allow"
    assert auto.rule == "decide_auto_mode"
