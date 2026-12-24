"""Approval floors that no setting removes (ADR-0073)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.api.routers.settings_rpc import tools_list
from spa_core.config import Settings
from spa_core.integrations.cua import predicates
from spa_core.integrations.cua_tools import OFFERS
from spa_core.policy import Grants, always_asks, effective_risk, may_always_allow
from spa_core.storage.skills import SkillStore
from spa_core.tools.base import Tool
from spa_core.tools.builtin.skills import skill_tools
from spa_core.tools.registry import ToolRegistry
from spa_model import ToolSpec

ASK = ("ask", ("once",))
ALLOW = ("allow", ())


def _tool(name: str, risk: str = "sensitive", **kw: Any) -> Tool:
    spec = ToolSpec(name, "", {"type": "object", "properties": {}})
    return Tool(spec=spec, risk=risk, run=lambda a: "", **kw)


def _case(what: str, tools: dict[str, Tool], tmp: Path) -> tuple[Tool, dict[str, Any]]:
    old = tmp / "note.txt"
    old.write_text("old", encoding="utf-8")
    hook = tmp / ".git" / "hooks" / "pre-commit"
    return {
        "run": (tools["run_command"], {"command": "echo hi", "folder": str(tmp)}),
        "pay": (_tool("shop__pay", side_effects=("money",)), {}),
        "click_pays": (_tool("page__click", pays=lambda a: True), {}),
        "startup": (tools["write_file"], {"path": str(hook), "content": "x"}),
        "open_script": (tools["open_path"], {"path": str(tmp / "tool.bat")}),
        "delete": (tools["delete_file"], {"path": str(old)}),
        "overwrite": (tools["write_file"], {"path": str(old), "content": "new"}),
    }[what]


# Written out by hand per row group, so the table does not repeat the rules' own logic. Neither
# the risk picked in Settings nor the approval mode changes an answer.
#                Default or Ask first, Never ask in a clean chat, Never ask after outside text
EXPECTED = {
    "run": (ASK, ASK, ASK),
    "pay": (ASK, ASK, ASK),
    "click_pays": (ASK, ASK, ASK),
    "startup": (ASK, ASK, ASK),
    "open_script": (ASK, ASK, ASK),
    "delete": (ASK, ALLOW, ASK),
    "overwrite": (ASK, ALLOW, ASK),
}


@pytest.mark.parametrize("what", EXPECTED)
@pytest.mark.parametrize("relabel", ["none", "read_only", "reversible"])
@pytest.mark.parametrize("approval", ["default", "ask", "never"])
@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("tainted", [False, True])
def test_floor_table(check, tools, tmp_path: Path, what, relabel, approval, mode, tainted) -> None:
    tool, args = _case(what, tools, tmp_path)
    key = tool.permission_key
    decision = check(
        tool,
        args,
        allowed=[tmp_path],
        overrides={} if relabel == "none" else {key: relabel},
        tool_approvals={key: approval},
        mode=mode,
        tainted=tainted,
    )
    asked, never_clean, never_after_outside_text = EXPECTED[what]
    expected = (
        asked if approval != "never" else never_after_outside_text if tainted else never_clean
    )
    assert (decision.action, decision.scopes) == expected, decision.reason


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_never_ask_does_not_cover_an_unseen_address_after_outside_text(check, mode) -> None:
    mail = _tool("mail__send", data_egress="sends email")
    args = {"to": "alex@example.org"}
    approvals = {mail.permission_key: "never"}
    clean = check(mail, args, tool_approvals=approvals, mode=mode)
    assert (clean.action, clean.scopes) == ALLOW
    unseen = check(mail, args, tool_approvals=approvals, mode=mode, tainted=True)
    assert (unseen.action, unseen.scopes) == ASK
    assert unseen.clarify_key  # looked up first, then asked about (ADR-0055)
    given = check(
        mail,
        args,
        tool_approvals=approvals,
        mode=mode,
        tainted=True,
        user_words="mail alex@example.org",
    )
    assert (given.action, given.scopes) == ALLOW


def _press(kind: str | None, **kw: Any) -> Tool:
    """A press inside an app that finishes ``kind`` there (ADR-0066)."""
    return _tool(
        "computer__click",
        side_effects=("computer",),
        app=lambda a: "mailer.exe",
        commits=lambda a: kind,
        **kw,
    )


# Auto mode itself asks only for deleting inside an app (ADR-0041, ADR-0066).
@pytest.mark.parametrize(
    ("kind", "mode", "expected"),
    [
        ("send", "manual", ASK),
        ("delete", "manual", ASK),
        ("point", "manual", ASK),
        ("delete", "auto", ASK),
        ("send", "auto", ALLOW),
    ],
)
def test_never_ask_does_not_cover_what_an_app_finishes_after_outside_text(
    check, kind, mode, expected
) -> None:
    press = _press(kind)
    approvals = {press.permission_key: "never"}
    clean = check(press, {}, tool_approvals=approvals, mode=mode)
    assert (clean.action, clean.scopes) == ALLOW
    after = check(press, {}, tool_approvals=approvals, mode=mode, tainted=True)
    assert (after.action, after.scopes) == expected


def test_a_send_grant_does_not_cover_a_delete_press(check) -> None:
    press = _press("delete", sends=lambda a: True, sends_to=lambda a: "mailer.exe")
    decision = check(
        press,
        {},
        grants=Grants(task={"app:mailer.exe"}),
        tool_approvals={press.permission_key: "never"},
        tainted=True,
        private=True,
    )
    assert (decision.action, decision.scopes) == ASK


@pytest.mark.parametrize("name", ["delete_file", "write_file"])
def test_never_ask_needs_a_way_back_even_in_a_clean_chat(
    check, tools, tmp_path: Path, recycle_bin, name
) -> None:
    old = tmp_path / "note.txt"
    old.write_text("old", encoding="utf-8")
    recycle_bin.no_bin.append(tmp_path)
    args = {"path": str(old)} | ({"content": "new"} if name == "write_file" else {})
    decision = check(tools[name], args, allowed=[tmp_path], tool_approvals={name: "never"})
    assert (decision.action, decision.scopes) == ASK
    assert "cannot be undone" in decision.reason


def test_never_ask_asks_before_a_delete_that_has_no_file(check) -> None:
    # A connected server's tool starts with an unknown risk; here the user marked it destructive.
    delete = _tool(
        "records__delete",
        risk="unknown",
        server_identity="records",
        remote_name="delete",
        data_egress="sends the call to the server",
    )
    decision = check(
        delete,
        {"id": "7"},
        overrides={delete.permission_key: "destructive"},
        tool_approvals={delete.permission_key: "never"},
    )
    assert (decision.action, decision.scopes) == ASK


def test_a_recyclable_delete_after_outside_text_says_it_can_be_undone(
    check, tools, tmp_path: Path
) -> None:
    old = tmp_path / "note.txt"
    old.write_text("old", encoding="utf-8")
    decision = check(
        tools["delete_file"],
        {"path": str(old)},
        allowed=[tmp_path],
        tool_approvals={"delete_file": "never"},
        tainted=True,
    )
    assert "Recycle Bin" in decision.reason


@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("tainted", [False, True])
def test_never_ask_stays_quiet_for_ordinary_work(
    check, tools, tmp_path: Path, mode, tainted
) -> None:
    calls = [
        (tools["list_files"], {"path": str(tmp_path)}),
        (tools["write_file"], {"path": str(tmp_path / "new.txt"), "content": "x"}),
        (_press(None), {}),
    ]
    for tool, args in calls:
        decision = check(
            tool,
            args,
            allowed=[tmp_path],
            tool_approvals={tool.permission_key: "never"},
            mode=mode,
            tainted=tainted,
        )
        assert (decision.action, decision.scopes) == ALLOW, tool.name


@pytest.mark.parametrize(
    "override", ["read_only", "reversible", "sensitive", "unknown", "destructive", "nonsense"]
)
def test_no_setting_lowers_a_destructive_tool(tools, override) -> None:
    overrides = {"delete_file": override}
    assert effective_risk(tools["delete_file"], {}, overrides) == "destructive"
    assert not may_always_allow(tools["delete_file"], overrides)


def test_a_setting_still_changes_the_risk_of_other_tools(tools) -> None:
    listing = tools["list_files"]
    assert effective_risk(listing, {}, {"list_files": "destructive"}) == "destructive"
    assert effective_risk(listing, {}, {"list_files": "nonsense"}) == "unknown"
    assert effective_risk(tools["fetch_url"], {}, {"fetch_url": "read_only"}) == "read_only"


def test_only_tools_that_run_code_or_pay_on_every_call_are_marked(tools, tmp_path: Path) -> None:
    others = [
        *skill_tools(SkillStore(tmp_path / "skills"), lambda: []),
        _tool("shop__pay", side_effects=("money",)),
        # Every computer tool, checked the way the list checks it: most depend on the call.
        *[_tool(f"computer__{name}", executes=predicates.executes(name)) for name in OFFERS],
        _tool("page__click", pays=lambda a: "order" in a),  # only the click that orders pays
    ]
    marked = {t.name for t in [*tools.values(), *others] if always_asks(t)}
    assert marked == {"run_command", "run_skill_script", "shop__pay", "computer__run_script"}


def test_the_tool_list_says_which_tools_always_ask(tools) -> None:
    listed = [tools["run_command"], tools["list_files"]]
    app = SimpleNamespace(
        settings=Settings(tool_approvals={"run_command": "never"}),
        tools=ToolRegistry(listed, lambda: [], Settings),
    )
    reasons = {t["name"]: t["spa"]["always_asks"] for t in tools_list(app)["tools"]}  # type: ignore[arg-type]
    assert reasons == {"run_command": "it can run programs or code", "list_files": None}
