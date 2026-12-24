"""What a failed call leaves behind: the circuit breaker's probe, its key and what counts against
it (ADR-0072), and a policy check that cannot finish."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import step_executor
from spa_core.agent.guards import CircuitBreaker, LoopGuard
from spa_core.agent.state import Cancelled, SessionState
from spa_core.agent.step_executor import StepExecutor
from spa_core.config import Settings
from spa_core.policy import Decision
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool
from spa_model import ToolCall

REFUSED = "Error: Connection refused by example.org."  # counts as an outage


class Bench:
    """A StepExecutor on a clock the test moves, with one tool that reaches the network."""

    def __init__(self, tmp_path: Path, memory: Memory, *, threshold: int = 1) -> None:
        self.now = 0.0
        self.answer = "approve"
        self.on_ask: Callable[[], None] = lambda: None
        self.fail: str | None = None  # what the next run of the tool raises
        self.ran: list[dict[str, Any]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.audit = AuditLog(tmp_path / "audit.jsonl")
        self.settings = Settings(allowed_folders=[str(tmp_path)])
        self.memory = memory
        self.session = SessionState()
        self.guard = LoopGuard(50)
        self.executor = StepExecutor(
            settings=lambda: self.settings,
            audit=self.audit,
            memory=memory,
            emit_task=lambda m, p: self.events.append((m, p)),
            set_state=lambda s: None,
            checkpoint=lambda: None,
            ask_approval=self._ask,
            wait_for_user=lambda need: "ok",
            user_words=lambda: "",
        )
        self.executor._breaker = CircuitBreaker(
            failure_threshold=threshold, cooldown_seconds=30, clock=lambda: self.now
        )
        self.tool = tool(
            "fetch",
            "Fetch a page.",
            object_schema([], url=text_param("The address."), q=text_param("Words.")),
            risk="sensitive",
            run=self._run,
            data_egress="the address is sent to its website",
        )

    def _ask(self, _tool: Tool, _args: dict[str, Any], _decision: Decision) -> str:
        self.on_ask()
        return self.answer

    def _run(self, args: dict[str, Any]) -> str:
        self.ran.append(args)
        if self.fail is not None:
            raise ToolFailed(self.fail)
        return f"ok {len(self.ran)}"

    def call(self, path: str = "a", *, host: str = "example.org", **extra: Any) -> str:
        call = ToolCall("fetch", {"url": f"https://{host}/{path}", **extra})
        return self.executor.execute(
            call, {"fetch": self.tool}, session=self.session, task=None, guard=self.guard
        )

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.audit.tail()]

    def open_the_breaker(self) -> None:
        self.fail = REFUSED
        self.call("first")
        self.fail = None
        assert "temporarily paused" in self.call("second")


@pytest.mark.parametrize(
    "ending", ["bad argument", "policy refusal", "rejected card", "stop", "crash", "repeated call"]
)
def test_a_probe_that_proves_nothing_leaves_the_next_call_free_to_probe(
    tmp_path: Path, memory: Memory, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    bench = Bench(tmp_path, memory)
    bench.open_the_breaker()
    bench.now = 31.0  # the cooldown is over: one probe goes through

    raised: type[BaseException] | None = None
    with monkeypatch.context() as m:
        if ending == "bad argument":
            bench.fail = "Error: that value is not valid."
        elif ending == "policy refusal":
            refusal = Decision("deny", "sensitive", "not here", rule="test")
            m.setattr(step_executor, "decide", lambda *a, **kw: refusal)
        elif ending == "rejected card":
            bench.answer = "reject"
        elif ending in ("stop", "crash"):
            raised = Cancelled if ending == "stop" else RuntimeError

            def end() -> None:
                assert raised is not None
                raise raised()

            bench.on_ask = end
        else:
            probe = ToolCall("fetch", {"url": "https://example.org/probe"})
            bench.guard.record_call_result(probe, "the same")
            bench.guard.record_call_result(probe, "the same")
        if raised:
            with pytest.raises(raised):
                bench.call("probe")
        else:
            bench.call("probe")

    bench.answer, bench.on_ask, bench.fail = "approve", lambda: None, None
    ran = len(bench.ran)
    assert bench.call("next").startswith("ok")
    assert len(bench.ran) == ran + 1


def test_a_probe_still_running_holds_the_only_slot(tmp_path: Path, memory: Memory) -> None:
    bench = Bench(tmp_path, memory)
    bench.open_the_breaker()
    bench.now = 31.0
    inside: list[str] = []

    def while_probing() -> None:
        bench.on_ask = lambda: None
        inside.append(bench.call("other"))
        inside.append(bench.call("third"))

    bench.on_ask = while_probing
    bench.call("probe")
    # Turning one caller away does not hand out the slot the probe still holds.
    assert len(inside) == 2 and all("already being probed" in text for text in inside)


def test_one_site_failing_does_not_pause_the_tool_for_other_sites(
    tmp_path: Path, memory: Memory
) -> None:
    bench = Bench(tmp_path, memory)
    bench.open_the_breaker()
    assert bench.call("page", host="example.net").startswith("ok")
    assert "temporarily paused" in bench.call("page", host="EXAMPLE.org")
    assert any(e.get("breaker") == "fetch:example.org" for e in bench.audit.tail())


def test_a_call_without_an_address_is_keyed_by_the_tool(tmp_path: Path, memory: Memory) -> None:
    bench = Bench(tmp_path, memory)
    bench.fail = REFUSED
    bench.executor.execute(
        ToolCall("fetch", {"q": "a"}), {"fetch": bench.tool},
        session=bench.session, task=None, guard=bench.guard,
    )  # fmt: skip
    assert any(e.get("breaker") == "fetch" for e in bench.audit.tail())


@pytest.mark.parametrize(
    "answer",
    [
        "Error: example.org refused to show this page to SPA (HTTP 401).",
        "Error: example.org refused to show this page to SPA (HTTP 403).",
        "Error: could not fetch https://example.org/a: HTTP Error 404: Not Found",
        "Error: could not fetch https://example.org/a: HTTP Error 410: Gone",
        "Client error '404 Not Found' for url 'https://example.org/a'",
    ],
)
def test_an_answer_from_the_site_is_not_an_outage(
    tmp_path: Path, memory: Memory, answer: str
) -> None:
    bench = Bench(tmp_path, memory, threshold=3)
    bench.fail = answer
    for path in ("one", "two", "three"):
        bench.guard = LoopGuard(50)  # only the breaker counts here, not the repeated text
        bench.call(path)
    bench.fail = None
    assert bench.call("four").startswith("ok")
    assert "circuit_opened" not in bench.kinds()


@pytest.mark.parametrize("helper", ["the tool's risk", "the default apps", "getting it ready"])
def test_a_policy_check_that_cannot_finish_runs_nothing(
    tmp_path: Path, memory: Memory, monkeypatch: pytest.MonkeyPatch, helper: str
) -> None:
    bench = Bench(tmp_path, memory)

    def broken(*args: Any) -> Any:
        raise ValueError("a value that must not be repeated")

    if helper == "the tool's risk":
        # Read-only, so only the failing check stands between this call and running.
        bench.tool.risk, bench.tool.risk_for = "read_only", broken
    elif helper == "getting it ready":

        def unprepared(*args: Any) -> Any:
            raise KeyError("a value that must not be repeated")

        bench.tool.risk, bench.tool.prepare = "read_only", unprepared
    else:
        monkeypatch.setattr(memory, "defaults", broken)
    result = bench.call()
    kind = "KeyError" if helper == "getting it ready" else "ValueError"
    assert result.startswith("Error:") and "Nothing ran" in result and kind in result
    assert "must not be repeated" not in result
    assert bench.ran == []
    logged = [e for e in bench.audit.tail() if e["kind"] == "policy_error"]
    assert [(e["tool"], e["error"]) for e in logged] == [("fetch", kind)]
    assert "tool.failed" in [m for m, _ in bench.events]


def test_stop_during_the_policy_check_still_stops(tmp_path: Path, memory: Memory) -> None:
    bench = Bench(tmp_path, memory)

    def stop(_args: dict[str, Any]) -> str:
        raise Cancelled

    bench.tool.risk_for = stop
    with pytest.raises(Cancelled):
        bench.call()
    assert bench.ran == [] and "policy_error" not in bench.kinds()
