"""Per-tool user approval overrides in Settings (ADR-0051, ADR-0073)."""

from __future__ import annotations

from pathlib import Path

from spa_core.config import Settings
from spa_core.tools.base import Tool
from spa_model import ToolSpec


def test_never_ask_covers_recoverable_deletes_and_clicks_but_not_code_or_payments(
    check, tools, tmp_path: Path
) -> None:
    target = tmp_path / "note.txt"
    target.write_text("old", encoding="utf-8")

    # A delete the Recycle Bin can undo, in a clean chat
    d_del = check(
        tools["delete_file"],
        {"path": str(target)},
        allowed=[tmp_path],
        tool_approvals={"delete_file": "never"},
    )
    assert d_del.action == "allow"
    assert d_del.rule == "decide_user_tool_approval"

    # Running code asks under every setting
    d_cmd = check(
        tools["run_command"],
        {"command": "echo hi"},
        allowed=[tmp_path],
        tool_approvals={"run_command": "never"},
    )
    assert (d_cmd.action, d_cmd.rule) == ("ask", "ask_code_execution")

    # Computer-use (CUA) tool
    cua_click = Tool(
        spec=ToolSpec("computer__click", "Click a control", {"type": "object", "properties": {}}),
        risk="sensitive",
        run=lambda a: "",
        source="computer",
        side_effects=("computer",),
    )
    assert check(cua_click, {}).action == "ask"
    d_cua = check(cua_click, {}, tool_approvals={cua_click.permission_key: "never"})
    assert d_cua.action == "allow"
    assert d_cua.rule == "decide_user_tool_approval"

    # So does paying
    pay = Tool(
        spec=ToolSpec("shop__pay", "Pay", {"type": "object", "properties": {}}),
        risk="sensitive",
        run=lambda a: "",
        side_effects=("money",),
    )
    d_pay = check(pay, {}, tool_approvals={pay.permission_key: "never"})
    assert (d_pay.action, d_pay.rule) == ("ask", "ask_payments")


def test_never_ask_keeps_hard_denies_and_taint_guards_active(check, tools) -> None:
    # Protected OS folder and credentials stay denied even with "never"
    d_sys = check(
        tools["write_file"],
        {"path": "/sys-protected/x", "content": "x"},
        allowed=["/"],
        tool_approvals={"write_file": "never"},
    )
    assert d_sys.action == "deny"

    d_sec = check(
        tools["read_file"],
        {"path": str(Path.home() / ".ssh" / "id_rsa")},
        tool_approvals={"read_file": "never"},
    )
    assert d_sec.action == "deny"

    # Prompt-injection taint guards stay active even when a tool is set to "never"
    sender = Tool(
        spec=ToolSpec("page__type", "", {"type": "object", "properties": {}}),
        risk="sensitive",
        run=lambda a: "",
        sends=lambda a: True,
        sends_to=lambda a: "site:example.com",
        typed=lambda a: a.get("text"),
    )
    d_egress = check(
        sender,
        {"text": "secret notes"},
        tainted=True,
        private=True,
        tool_approvals={sender.permission_key: "never"},
    )
    assert d_egress.action == "ask"

    d_mem = check(
        tools["remember"],
        {"text": "injected"},
        tainted=True,
        tool_approvals={"remember": "never"},
    )
    assert d_mem.action == "ask"


def test_ask_override_forces_read_only_and_auto_mode_tools_to_ask(
    check, tools, tmp_path: Path
) -> None:
    d_ro = check(
        tools["list_files"],
        {"path": str(tmp_path)},
        tool_approvals={"list_files": "ask"},
    )
    assert (d_ro.action, d_ro.scopes) == ("ask", ("once",))
    assert d_ro.rule == "decide_user_tool_approval"

    d_auto = check(
        tools["fetch_url"],
        {"url": "https://example.com"},
        mode="auto",
        tool_approvals={"fetch_url": "ask"},
    )
    assert (d_auto.action, d_auto.scopes) == ("ask", ("once",))


def test_settings_validates_tool_approvals() -> None:
    s = Settings.from_dict(
        {
            "tool_approvals": {
                "delete_file": "never",
                "read_file": "ask",
                "bad_val": "always",
                "": "never",
            }
        }
    )
    assert s.tool_approvals == {"delete_file": "never", "read_file": "ask"}
