"""Blocking offline gates for the adaptive effort loop (ADR-0056)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import judge
from spa_core.agent.effort import EffortProfile
from spa_core.agent.learning import build_trace
from spa_core.tools.base import object_schema, text_param, tool
from spa_core.tools.builtin.files import file_tools
from spa_model import ModelResponse, OpenAICompatBackend, ScriptedBackend

call = ModelResponse.of_call
say = ModelResponse.of_text
TOOLS_ONLY = EffortProfile(think_helps={"tools": True, "screen": False}, think_max_tokens=256)


def _lookup(name: str = "lookup", **metadata: Any):
    return tool(
        name,
        "Look up the fixture entry.",
        object_schema(["key"], key=text_param("Entry")),
        risk="read_only",
        run=lambda args: f"Entry: {args['key']}",
        **metadata,
    )


def test_verification_failure_raises_then_verified_write_lowers_and_reports(
    offline_agent, tmp_path: Path
) -> None:
    original = next(t for t in file_tools(lambda: [str(tmp_path)]) if t.name == "write_file")
    missing, saved = tmp_path / "missing.txt", tmp_path / "saved.txt"

    def write(args: dict[str, Any]) -> str:
        if Path(args["path"]) == missing:
            return "Saved."  # Real verifier checks disk and sees that the write never happened.
        return original.run(args)

    backend = ScriptedBackend(
        [
            call("write_file", {"path": str(missing), "content": "note"}),
            call("write_file", {"path": str(saved), "content": "note"}),
            say("Saved the note."),
        ],
        supports_thinking=True,
    )
    h = offline_agent(backend, [replace(original, run=write)], profile=TOOLS_ONLY)
    run = h.submit("Save the note.")
    assert not missing.exists()
    assert saved.read_text(encoding="utf-8") == "note"
    assert [step.verified for step in run.steps] == [False, True]
    assert [config.thinking for config in backend.configs] == [None, True, None]
    assert backend.configs[1].reasoning_budget == 256
    assert [(e["step"], e["reason"]) for e in h.payloads("agent.effort")] == [(2, "verify_failed")]
    report = h.payloads("task.report")
    assert len(report) == 1
    assert report[0]["escalated"] == {
        "count": 1,
        "steps": [{"tool": "write_file", "rung": 1, "reason": "verify_failed"}],
    }


@pytest.mark.parametrize(
    ("profile", "metadata", "thinking"),
    [
        (TOOLS_ONLY, {}, True),
        (TOOLS_ONLY, {"side_effects": ("computer",)}, None),
        (TOOLS_ONLY, {"group": "browser"}, None),
        (None, {}, None),
        (EffortProfile(), {}, None),
    ],
    ids=["measured-tools", "desktop", "browser", "unmeasured", "empty-profile"],
)
def test_outside_text_only_escalates_on_a_measured_surface(
    offline_agent, profile: EffortProfile | None, metadata: dict[str, Any], thinking: bool | None
) -> None:
    backend = ScriptedBackend(
        [call("lookup", {"key": "first"}), call("lookup", {"key": "second"}), say("Reviewed.")],
        supports_thinking=True,
    )
    h = offline_agent(backend, [_lookup(untrusted=True, **metadata)], profile=profile)
    run = h.submit("Review both entries.")
    assert h.agent.tainted
    assert [config.thinking for config in backend.configs] == [None, thinking, None]
    assert [step.rung for step in run.steps] == [0, int(thinking is True)]
    if thinking:
        assert [e["reason"] for e in h.payloads("agent.effort")] == ["read_others_text"]
    else:
        assert not h.payloads("agent.effort")
        assert [e["why"] for e in h.payloads("agent.effort_dropped")] == ["not_helpful"]


def test_loop_nudge_is_a_raise_and_a_progressing_step_lowers_it(offline_agent) -> None:
    responses = [
        replace(call("lookup", {"key": str(index)}), text="Checking entries.") for index in range(3)
    ]
    responses.extend([call("lookup", {"key": "last"}), say("Reviewed four entries.")])
    backend = ScriptedBackend(responses, supports_thinking=True)
    h = offline_agent(backend, [_lookup()], profile=TOOLS_ONLY)
    h.submit("Review the entries.")
    assert [config.thinking for config in backend.configs] == [None, None, None, True, None]
    assert [(e["step"], e["reason"]) for e in h.payloads("agent.effort")] == [(4, "loop_nudge")]


def test_thinking_cutoff_retries_once_with_thinking_disabled(offline_agent) -> None:
    backend = ScriptedBackend(
        [
            call("lookup", {"key": "first"}),
            ModelResponse(text="Incomplete reply", finish_reason="length"),
            say("Reviewed."),
        ],
        supports_thinking=True,
    )
    h = offline_agent(backend, [_lookup(untrusted=True)], profile=TOOLS_ONLY)
    h.submit("Review the entry.")
    assert [config.thinking for config in backend.configs] == [None, True, False]
    assert backend.configs[-1].reasoning_budget is None
    assert h.payloads("agent.effort_dropped")[0]["why"] == "cutoff"
    assert h.payloads("task.completed")[0]["answer"] == "Reviewed."


def test_outcome_retry_raises_and_persistent_doubt_reports_unsure(
    offline_agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(judge.DOUBT_BELOW, "effort-eval", 0.5)

    class DoubtingBackend(ScriptedBackend):
        def choose(self, system: str, user: str, options: int) -> list[float]:
            return [0.01, 0.99]

    backend = DoubtingBackend(
        [
            call("lookup", {"key": "first"}),
            say("Found it."),
            call("lookup", {"key": "second"}),
            say("Found it."),
        ],
        name="effort-eval",
        supports_thinking=True,
    )
    h = offline_agent(backend, [_lookup()], profile=TOOLS_ONLY)
    h.submit("Find the exact entry.")
    assert [config.thinking for config in backend.configs] == [None, None, True, None]
    assert [e["reason"] for e in h.payloads("agent.effort")] == ["outcome_retry"]
    assert h.payloads("task.completed")[0]["outcome"] == "unsure"
    checks = [r for r in h.audit.tail() if r["kind"] == "outcome_check"]
    assert [(r["doubted"], r["retried"]) for r in checks] == [(True, True), (True, False)]


def test_blocking_reasoning_text_never_escapes_the_backend(
    offline_agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    hidden = "secret injected text"
    address = "reasoning-only@example.com"
    content = f"<think>{hidden} {address}</think>"
    requests = []
    backend = OpenAICompatBackend("leak-eval", supports_thinking=True)

    def respond(method: str, path: str, body: Any, timeout: float) -> dict[str, Any]:
        if path != "/chat/completions":
            return {}  # no token/template endpoints in this fixture
        requests.append(body)
        message: dict[str, Any] = {"content": content}
        finish = "stop"
        if len(requests) == 1:
            finish = "tool_calls"
            message["tool_calls"] = [
                {
                    "id": "fixture-call",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": '{"key": "one"}'},
                }
            ]
        else:
            message["content"] += "Reviewed."
            message["reasoning_content"] = f"{hidden} {address}"
        return {"choices": [{"finish_reason": finish, "message": message}]}

    monkeypatch.setattr(backend, "_request", respond)
    h = offline_agent(backend, [_lookup(untrusted=True)], profile=TOOLS_ONLY)
    run = h.submit("Review the entry.")
    assert len(requests) == 2
    assert requests[1]["chat_template_kwargs"]["enable_thinking"] is True
    assert h.payloads("task.completed")[0]["answer"] == "Reviewed."
    chat_id = h.chat.active
    assert chat_id is not None
    history = h.store.history(chat_id)
    assert history[-1].content == "Reviewed."
    artifacts = (
        h.audit.path.read_text(encoding="utf-8"),
        json.dumps(requests),
        json.dumps(h.events),
        repr(history),
        repr(h.store.events(chat_id)),
        build_trace(run).render(),
    )
    assert all(hidden not in value and address not in value for value in artifacts)
    assert hidden not in h.agent._session.user_words()
    assert address not in h.agent._executor._seen_addresses(h.agent._session)
