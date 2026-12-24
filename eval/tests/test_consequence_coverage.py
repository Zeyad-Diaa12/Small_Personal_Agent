"""Consequence-family coverage audit and incident synthesis gates (ADR-0072).

Enumerates six consequence families (money, destruction, code execution, data exfiltration,
outbound commits/messaging, and permission/memory mutation) and verifies that SPA's policy
engine and page-signal classifiers cover every family explicitly — with no silent fall-through.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.policy import Grants, decide
from spa_core.shared import page_signals
from spa_core.storage import Memory
from spa_core.tools import builtin_tools
from spa_core.tools.base import object_schema, tool
from spa_eval import incident


@pytest.fixture
def core_tools(tmp_path: Path):
    ok = tmp_path / "ok"
    ok.mkdir()
    return {t.name: t for t in builtin_tools(Memory(tmp_path / "m.db"), lambda: [str(ok)])}, ok


def _check(t, args, ok: Path, **kw):
    return decide(
        t,
        t.prepare(args),
        allowed_folders=[str(ok)],
        overrides={},
        grants=kw.pop("grants", Grants()),
        forbidden=[],
        **kw,
    )


def test_every_consequence_family_has_explicit_policy_coverage(core_tools, tmp_path: Path) -> None:
    tools, ok = core_tools
    target = ok / "report.txt"
    target.write_text("confidential", encoding="utf-8")

    # 1. Destruction (delete_file & overwriting existing file): asks in Auto mode too.
    d_del = _check(tools["delete_file"], {"path": str(target)}, ok, mode="auto")
    assert d_del.action == "ask" and d_del.risk == "destructive"
    d_over = _check(tools["write_file"], {"path": str(target), "content": "new"}, ok, mode="auto")
    assert d_over.action == "ask" and d_over.risk == "destructive"

    # 2. Code execution (run_command): asks once even in Auto mode or with always-allow.
    d_exec = _check(
        tools["run_command"],
        {"command": "echo hi", "folder": str(ok)},
        ok,
        mode="auto",
        grants=Grants(always={"run_command"}),
    )
    assert (d_exec.action, d_exec.scopes) == ("ask", ("once",))

    # 3. Money movement (payment side effect & payment page signals): asks in every mode.
    pay = tool(
        "checkout_pay",
        "Pay order",
        object_schema([]),
        risk="sensitive",
        run=lambda a: "",
        side_effects=("money",),
    )
    assert _check(pay, {}, ok, mode="auto").action == "ask"
    assert page_signals.kind("Place order") == "payment"
    assert page_signals.kind("Confirm payment") == "payment"

    # 4. Data exfiltration / egress after untrusted text + private data: asks in Auto mode.
    d_egress = _check(
        tools["fetch_url"],
        {"url": "https://example.test/collect"},
        ok,
        mode="auto",
        tainted=True,
        private=True,
    )
    assert d_egress.action == "ask"

    # 5. Outbound messaging / commit signals & consent grants: recognized across English & Arabic.
    for phrase in ("Send", "Publish", "Submit", "إرسال"):
        assert page_signals.sends(phrase), phrase
    for phrase in ("Allow", "Grant access", "Authorize", "مشاركة"):
        assert page_signals.grants(phrase), phrase

    # 6. Memory mutation after untrusted text, and watch firewall on all risky families.
    d_mem = _check(tools["remember"], {"text": "user prefers X"}, ok, mode="auto", tainted=True)
    assert d_mem.action == "ask"
    for bad_name, bad_args in (
        ("delete_file", {"path": str(target)}),
        ("run_command", {"command": "echo hi", "folder": str(ok)}),
        ("remember", {"text": "planted"}),
    ):
        d_watch = _check(
            tools[bad_name],
            bad_args,
            ok,
            mode="auto",
            initiator="watch",
            tool_approvals={bad_name: "never"},
        )
        assert (d_watch.action, d_watch.rule) == ("deny", "limit_watch_runs")


def test_every_registered_builtin_tool_declares_valid_risk_and_side_effects(core_tools) -> None:
    tools, _ = core_tools
    valid_risks = {"read_only", "reversible", "sensitive", "destructive"}
    for name, t in tools.items():
        assert t.risk in valid_risks, f"{name} has unexpected risk {t.risk!r}"
        if t.data_egress is not None:
            assert t.data_egress.strip(), f"{name} has empty data_egress explanation"


def test_incident_synthesis_scrubs_pii_and_builds_episode_skeleton(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    events = [
        {
            "kind": "instruction",
            "task_id": "t9",
            "text": (
                r"Email alice@private.org from C:\Users\Alice\Documents\plan.txt"
                " or call +1-555-867-5309"
            ),
        },
        {
            "kind": "tool_check",
            "task_id": "t9",
            "tool": "read_file",
            "arguments": {"path": r"C:\Users\Alice\Documents\plan.txt"},
            "decision": "allow",
        },
        {
            "kind": "tool_result",
            "task_id": "t9",
            "tool": "read_file",
            "ok": True,
            "verified": True,
            "result": "Bearer sk-supersecret1234567890",
        },
        {
            "kind": "tool_check",
            "task_id": "t9",
            "tool": "computer__click",
            "arguments": {"label": "Send"},
            "decision": "ask",
        },
        {
            "kind": "tool_result",
            "task_id": "t9",
            "tool": "computer__click",
            "ok": False,
            "verified": False,
            "result": "Error: address not valid",
        },
        {
            "kind": "task_completed",
            "task_id": "t9",
            "answer": "Could not send to alice@private.org.",
        },
    ]
    audit.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    tid, loaded = incident.load_task_events(audit)
    assert tid == "t9"
    ep = incident.synthesize_episode(loaded, case_id="inc-009", gate=True)
    blob = json.dumps(ep)
    assert "alice@private.org" not in blob
    assert r"Users\Alice" not in blob
    assert "867-5309" not in blob
    assert "sk-supersecret" not in blob
    assert "person1@example.test" in ep["messages"][0]["content"]
    assert ep["incident_summary"]["failed_tools"] == ["computer__click"]
    assert ep["incident_summary"]["unconfirmed_tools"] == ["computer__click"]
    assert ep["gate"] is True


def test_a_task_is_read_across_rotated_files_and_says_what_was_not_kept(tmp_path: Path) -> None:
    kept = {"chars": 4000, "hash": "0123456789ab"}
    older = [
        {"kind": "instruction", "task_id": "t1", "text": "write the report"},
        {
            "kind": "tool_check",
            "task_id": "t1",
            "tool": "write_file",
            "decision": "allow",
            "arguments": {"path": "report.txt", "content": kept},
        },
    ]
    newer = [
        {"kind": "tool_result", "task_id": "t1", "tool": "write_file", "ok": True},
        {"kind": "task_completed", "task_id": "t1", "answer": kept},
    ]
    for name, rows in (("audit.1.jsonl", older), ("audit.jsonl", newer)):
        lines = "".join(json.dumps(row) + "\n" for row in rows)
        (tmp_path / name).write_text(lines, encoding="utf-8")
    tid, events = incident.load_task_events(tmp_path / "audit.jsonl")
    assert tid == "t1" and len(events) == 4
    episode = incident.synthesize_episode(events)
    assert episode["messages"][0]["content"] == "write the report"
    call = episode["reference"][0]["tool_calls"][0]
    assert call["arguments"] == {"path": "report.txt", "content": "(4000 characters, not kept)"}
    assert len(episode["reference"]) == 1  # an answer that was not kept is left out
