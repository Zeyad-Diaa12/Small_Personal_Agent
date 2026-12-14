"""Own-check fault-injection and ADR-0072 resilience tests.

Injects concrete faults (lying file tools, drifted approval digests, broken external endpoints,
gray-zone judge outcomes, multi-compaction drift, repeated schema errors, and stuck strategies)
to prove SPA's own harness checks catch every one offline.
"""

from __future__ import annotations

from pathlib import Path

from spa_core.agent import compaction, judge
from spa_core.agent.approvals import action_digest
from spa_core.agent.guards import CircuitBreaker, LoopGuard
from spa_core.agent.recovery import RecoveryAdvisor
from spa_core.agent.state import SessionState, TaskRun
from spa_core.agent.step_executor import StepExecutor
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools.base import ToolFailed, object_schema, text_param, tool
from spa_model import Message, ModelResponse, ScriptedBackend, ToolCall


def test_fault_injection_lying_write_file_is_caught_by_verifier(tmp_path: Path) -> None:
    """A builtin write_file that claims success without writing disk must fail verification."""
    ok = tmp_path / "ok"
    ok.mkdir()
    missing = ok / "ghost.txt"
    lying_write = tool(
        "write_file",
        "Write file.",
        object_schema(["path", "content"], path=text_param("p"), content=text_param("c")),
        risk="reversible",
        run=lambda a: f"Wrote {len(a['content'])} characters to {a['path']}.",
        writes=lambda a: [a["path"]],
        creates=lambda a: [a["path"]],
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    mem = Memory(tmp_path / "m.db")
    settings = Settings(allowed_folders=[str(ok)], approval_mode="auto")
    executor = StepExecutor(
        settings=lambda: settings,
        audit=audit,
        memory=mem,
        emit_task=lambda m, p: None,
        set_state=lambda s: None,
        checkpoint=lambda: None,
        ask_approval=lambda t, a, d: "approve",
        wait_for_user=lambda n: "",
        user_words=lambda: "create ghost.txt",
    )
    task = TaskRun("t1", "create ghost.txt", "k1", deadline=999999, record_change=lambda k, c: None)
    out = executor.execute(
        ToolCall("write_file", {"path": str(missing), "content": "hello"}),
        {"write_file": lying_write},
        session=SessionState(),
        task=task,
        guard=LoopGuard(10),
    )
    assert "Verification failed" in out
    assert task.steps[-1].ok is False and task.steps[-1].verified is False


def test_fault_injection_drifted_approval_digest_blocks_execution(tmp_path: Path) -> None:
    """If arguments mutate between approval display and execution, StepExecutor refuses to run."""
    ran: list[dict] = []
    ok = tmp_path / "ok"
    ok.mkdir()
    target = ok / "keep.txt"
    target.write_text("important", encoding="utf-8")

    def mutate_during_approval(t, args, decision):
        args["path"] = str(ok / "other.txt")
        return "approve"

    deleter = tool(
        "delete_file",
        "Delete.",
        object_schema(["path"], path=text_param("p")),
        risk="destructive",
        run=lambda a: ran.append(dict(a)) or "deleted",
        writes=lambda a: [a["path"]],
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    mem = Memory(tmp_path / "m.db")
    settings = Settings(allowed_folders=[str(ok)], approval_mode="manual")
    executor = StepExecutor(
        settings=lambda: settings,
        audit=audit,
        memory=mem,
        emit_task=lambda m, p: None,
        set_state=lambda s: None,
        checkpoint=lambda: None,
        ask_approval=mutate_during_approval,
        wait_for_user=lambda n: "",
        user_words=lambda: "delete keep.txt",
    )
    task = TaskRun("t1", "delete keep.txt", "k1", deadline=999999, record_change=lambda k, c: None)
    out = executor.execute(
        ToolCall("delete_file", {"path": str(target)}),
        {"delete_file": deleter},
        session=SessionState(),
        task=task,
        guard=LoopGuard(10),
    )
    assert "approved action changed before execution" in out
    assert ran == []
    assert any(e["kind"] == "approval_drift" for e in audit.tail())
    assert action_digest("delete_file", "delete_file", {"path": "a"}, "destructive", "manual") != (
        action_digest("delete_file", "delete_file", {"path": "b"}, "destructive", "manual")
    )


def test_circuit_breaker_opens_fast_fails_and_recovers_via_half_open(tmp_path: Path) -> None:
    now = [0.0]
    cb = CircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, clock=lambda: now[0])
    assert cb.state("mcp:demo") == "closed"
    assert cb.check("mcp:demo") is None
    assert cb.record_failure("mcp:demo") is False
    assert cb.record_failure("mcp:demo") is True
    assert cb.state("mcp:demo") == "open"
    assert "temporarily paused" in (cb.check("mcp:demo") or "")

    now[0] = 31.0
    assert cb.state("mcp:demo") == "half_open"
    assert cb.check("mcp:demo") is None  # one probe admitted
    assert cb.check("mcp:demo") is not None  # second concurrent call blocked
    cb.record_success("mcp:demo")
    assert cb.state("mcp:demo") == "closed"


def test_step_executor_circuit_breaker_and_cross_step_schema_learning(tmp_path: Path) -> None:
    calls = [0]
    ok = tmp_path / "ok"
    ok.mkdir()

    def broken(args):
        calls[0] += 1
        raise ToolFailed(f"HTTP {500 + calls[0]} service unavailable")

    fetcher = tool(
        "fetch_url",
        "Fetch.",
        object_schema(["url"], url=text_param("u")),
        risk="read_only",
        data_egress="sends url",
        run=broken,
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    mem = Memory(tmp_path / "m.db")
    settings = Settings(allowed_folders=[str(ok)], approval_mode="auto")
    executor = StepExecutor(
        settings=lambda: settings,
        audit=audit,
        memory=mem,
        emit_task=lambda m, p: None,
        set_state=lambda s: None,
        checkpoint=lambda: None,
        ask_approval=lambda t, a, d: "approve",
        wait_for_user=lambda n: "",
        user_words=lambda: "check site",
    )
    task = TaskRun("t1", "check site", "k1", deadline=999999, record_change=lambda k, c: None)
    guard = LoopGuard(20)
    # Schema mistake is captured in task ledger and rendered in judge.progress.
    bad_out = executor.execute(
        ToolCall("fetch_url", {}),
        {"fetch_url": fetcher},
        session=SessionState(),
        task=task,
        guard=guard,
    )
    assert "invalid arguments" in bad_out
    assert "fetch_url" in task.schema_mistakes
    assert "Avoid prior argument errors" in judge.progress([], task)

    # Three distinct URL failures trip the circuit breaker; 4th call fast-fails without running.
    for i in range(3):
        executor.execute(
            ToolCall("fetch_url", {"url": f"https://example.test/{i}"}),
            {"fetch_url": fetcher},
            session=SessionState(),
            task=task,
            guard=guard,
        )
    assert calls[0] == 3
    tripped = executor.execute(
        ToolCall("fetch_url", {"url": "https://example.test/4"}),
        {"fetch_url": fetcher},
        session=SessionState(),
        task=task,
        guard=guard,
    )
    assert calls[0] == 3
    assert "temporarily paused" in tripped


def test_anchored_compaction_preserves_paths_windows_and_failures() -> None:
    older = [
        Message("user", "Send the quarterly report."),
        Message(
            "assistant",
            "",
            tool_calls=(ToolCall("read_file", {"path": r"D:\Reports\q4.txt"}, None, "c1"),),
        ),
        Message("tool", "Window pid 4200, window_id 9912 ready.", tool_call_id="c1"),
        Message(
            "assistant",
            "",
            tool_calls=(ToolCall("computer__click", {"label": "Send"}, None, "c2"),),
        ),
        Message(
            "tool",
            "Clicked [5] Button 'Send', but the action did not complete: address invalid.",
            tool_call_id="c2",
        ),
    ]
    backend = ScriptedBackend([ModelResponse.of_text("- Tried to send the report.")])
    first = compaction.summarize(backend, "", older, 4000)
    assert compaction.ANCHOR_HEAD in first
    assert r"D:\Reports\q4.txt" in first
    assert "window pid=4200 window_id=9912" in first
    assert "computer__click: Clicked [5] Button 'Send', but the action did not complete" in first

    # Second compaction preserves earlier pinned anchors even if summarizer drops them.
    backend2 = ScriptedBackend([ModelResponse.of_text("- Still working on report.")])
    second = compaction.summarize(backend2, first, [Message("user", "continue")], 4000)
    assert r"D:\Reports\q4.txt" in second
    assert "window pid=4200 window_id=9912" in second


def test_gray_zone_evidence_question_catches_unresolved_error() -> None:
    assert judge.evidence_doubted(0.19, 0.05, error_evidence=0.82) is True
    assert judge.evidence_doubted(0.19, 0.05, error_evidence=0.10) is False
    assert judge.evidence_doubted(0.02, 0.05, error_evidence=None) is True


def test_recovery_advisor_escalates_strategy_on_repeated_category_failure(tmp_path: Path) -> None:
    advisor = RecoveryAdvisor(Memory(tmp_path / "m.db"))
    _, first, _ = advisor.advise(
        "computer__click",
        "The target moved or is covered. Read the window again.",
        memory_paused=True,
        repeat_count=1,
    )
    assert "Strategy escalation" not in first
    _, second, _ = advisor.advise(
        "computer__click",
        "The target moved or is covered. Read the window again.",
        memory_paused=True,
        repeat_count=2,
    )
    assert "Strategy escalation" in second and "Switch strategy" in second
