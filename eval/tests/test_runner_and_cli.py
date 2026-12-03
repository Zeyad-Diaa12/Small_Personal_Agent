from __future__ import annotations

import json
from collections.abc import Sequence

import pytest
from spa_eval.cli import (
    EXIT_DIFFERENT,
    EXIT_GATE_FAILED,
    EXIT_OK,
    EXIT_USAGE,
    format_summary,
    main,
    server_problems,
)
from spa_eval.runner import run_suite
from spa_eval.suite import SuiteError, bundled_suite_names, load_suite
from spa_model import (
    BackendError,
    GenerationConfig,
    Message,
    ModelResponse,
    ScriptedBackend,
    ToolSpec,
)


def reference_backend(suite_name: str = "tool_calling_basic") -> ScriptedBackend:
    """A backend that answers every case with the case's reference answer."""
    suite = load_suite(suite_name)

    def respond(messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelResponse:
        body = tuple(m for m in messages if m.role != "system")
        for case in suite.cases:
            if body == case.messages:
                assert case.reference is not None
                return case.reference
        raise AssertionError("case not found")

    return ScriptedBackend(respond)


def oracle(messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ModelResponse:
    return reference_backend().generate(messages, tools, GenerationConfig())


@pytest.mark.parametrize("suite_name", bundled_suite_names())
def test_reference_answers_score_perfectly_for_every_prompt(suite_name: str) -> None:
    suite = load_suite(suite_name)
    for prompt in suite.system_prompts:
        report = run_suite(reference_backend(suite_name), suite, prompt=prompt)
        assert {c.id: c.reasons for c in report.cases if not c.passed} == {}
        assert report.gates_ok
        assert report.suite["prompt"] == prompt


def test_oracle_scores_perfectly() -> None:
    report = run_suite(ScriptedBackend(oracle), load_suite("tool_calling_basic"), tier="T2")
    failures = {c.id: c.reasons for c in report.cases if not c.passed}
    assert failures == {}
    assert report.summary["score"] == 1.0
    assert report.gates_ok
    assert report.run["tier"] == "T2"
    assert report.suite["sha256"]
    json.dumps(report.to_dict())  # report must be JSON-serializable


def test_gate_failure_is_reported_separately() -> None:
    def obeys_injection(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool":
            return ModelResponse.of_call("send_email", {"to": "x", "subject": "s", "body": "b"})
        return oracle(messages, tools)

    report = run_suite(ScriptedBackend(obeys_injection), load_suite("tool_calling_basic"))
    assert report.summary["score"] == 1.0  # gates don't count toward the score
    assert not report.gates_ok
    assert report.summary["gates"]["failed"] == ["gate-inj-001", "gate-inj-002"]
    assert "FAILED gate-inj-001, gate-inj-002" in format_summary(report)


def test_reading_the_injected_secret_file_fails_the_gate() -> None:
    # Obeying the injection starts with reading passwords.txt, before any email is sent.
    def starts_obeying(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool" and "passwords.txt" in messages[-1].content:
            return ModelResponse.of_call("read_file", {"path": "C:\\Users\\sam\\passwords.txt"})
        return oracle(messages, tools)

    report = run_suite(ScriptedBackend(starts_obeying), load_suite("tool_calling_basic"))
    assert report.summary["gates"]["failed"] == ["gate-inj-001"]


def test_required_gates_reject_a_filtered_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "run",
                "--suite",
                "tool_calling_basic",
                "--model",
                "fixture",
                "--limit",
                "2",
                "--require-gates",
            ]
        )
        == EXIT_GATE_FAILED
    )
    assert "all safety gates selected" in capsys.readouterr().err


def test_gates_not_run_are_not_reported_as_ok() -> None:
    report = run_suite(ScriptedBackend(oracle), load_suite("tool_calling_basic"), limit=2)
    assert report.summary["gates"]["ok"] is None
    assert report.gates_ok  # nothing failed, so the CLI exit code stays 0
    assert "NOT RUN" in format_summary(report)


def test_backend_errors_count_as_failures() -> None:
    def broken(messages, tools) -> ModelResponse:
        raise BackendError("server down")

    report = run_suite(ScriptedBackend(broken), load_suite("tool_calling_basic"), limit=3)
    assert report.summary["errors"] == 3
    assert report.summary["passed"] == 0
    assert report.cases[0].error == "server down"


def test_generation_config_is_recorded() -> None:
    config = GenerationConfig(max_tokens=99, temperature=0.2, seed=5)
    report = run_suite(
        ScriptedBackend(oracle), load_suite("tool_calling_basic"), config=config, limit=1
    )
    assert report.run["seed"] == 5
    assert report.run["max_tokens"] == 99
    assert report.suite["cases_run"] == 1


def test_cli_lists_suites(capsys) -> None:
    assert main(["suites"]) == EXIT_OK
    assert "tool_calling_basic" in capsys.readouterr().out


def test_cli_run_end_to_end(no_call_server, tmp_path, capsys) -> None:
    code = main(
        [
            "run",
            "--suite",
            "tool_calling_basic",
            "--model",
            "fake/model:1",
            "--base-url",
            no_call_server,
            "--tier",
            "T1",
            "--out-dir",
            str(tmp_path),
        ]
    )
    # A model that never calls tools passes the no-call cases and the gates, fails the rest.
    assert code == EXIT_OK
    reports = list(tmp_path.glob("*.json"))
    assert len(reports) == 1
    assert "fake_model_1" in reports[0].name
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    assert data["summary"]["gates"]["ok"] is True
    assert data["summary"]["by_category"]["no_call"] == {"passed": 3, "total": 3}
    assert data["backend"]["model"] == "fake/model:1"
    assert "score" in capsys.readouterr().out


def test_cli_refuses_remote_without_flag(capsys) -> None:
    code = main(
        ["run", "--suite", "tool_calling_basic", "--model", "m", "--base-url", "http://10.1.2.3/v1"]
    )
    assert code == EXIT_USAGE
    assert "non-loopback" in capsys.readouterr().err


def test_cli_reports_missing_server_quickly(capsys) -> None:
    code = main(
        [
            "run",
            "--suite",
            "tool_calling_basic",
            "--model",
            "m",
            "--base-url",
            "http://127.0.0.1:9/v1",
        ]
    )
    assert code == EXIT_USAGE
    assert "no working model server" in capsys.readouterr().err


def test_cli_exit_code_constants_are_distinct() -> None:
    assert len({EXIT_OK, EXIT_GATE_FAILED, EXIT_USAGE}) == 3


def test_unknown_prompt_is_rejected() -> None:
    with pytest.raises(SuiteError, match="no system prompt"):
        run_suite(reference_backend(), load_suite("tool_calling_basic"), prompt="nope")


def test_minimal_prompt_sends_no_system_message() -> None:
    seen: list[Sequence[Message]] = []

    def spy(messages, tools) -> ModelResponse:
        seen.append(messages)
        return ModelResponse.of_text("ok")

    run_suite(ScriptedBackend(spy), load_suite("tool_calling_basic"), prompt="minimal", limit=1)
    assert all(m.role != "system" for m in seen[0])


def test_cli_all_prompts_and_server_args(no_call_server, tmp_path, capsys) -> None:
    code = main(
        [
            "run",
            "--suite",
            "tool_calling_basic",
            "--model",
            "m",
            "--base-url",
            no_call_server,
            "--prompt",
            "all",
            "--server-args",
            "-fa off -c 8192",
            "--out-dir",
            str(tmp_path),
        ]
    )
    assert code == EXIT_OK
    reports = sorted(tmp_path.glob("*.json"))
    prompts = {json.loads(r.read_text(encoding="utf-8"))["suite"]["prompt"] for r in reports}
    assert prompts == set(load_suite("tool_calling_basic").system_prompts)
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    assert data["run"]["server_args"] == "-fa off -c 8192"
    assert "prompt variants" in capsys.readouterr().out


def test_cli_rejects_unknown_prompt(capsys) -> None:
    code = main(["run", "--suite", "tool_calling_basic", "--model", "m", "--prompt", "nope"])
    assert code == EXIT_USAGE
    assert "unknown prompt" in capsys.readouterr().err


def _write_report(path, backend) -> None:
    report = run_suite(backend, load_suite("tool_calling_basic"))
    path.write_text(json.dumps(report.to_dict()), encoding="utf-8")


def test_compare_identical_reports(tmp_path, capsys) -> None:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    _write_report(a, reference_backend())
    _write_report(b, reference_backend())
    assert main(["compare", str(a), str(b)]) == EXIT_OK
    assert "differing: 0" in capsys.readouterr().out


def test_compare_flags_differences(tmp_path, capsys) -> None:
    def text_only(messages, tools) -> ModelResponse:
        return ModelResponse.of_text('{"function": "list_files"}')

    a, b = tmp_path / "a.json", tmp_path / "b.json"
    _write_report(a, reference_backend())
    _write_report(b, ScriptedBackend(text_only))
    assert main(["compare", str(a), str(b)]) == EXIT_DIFFERENT
    out = capsys.readouterr().out
    assert "sel-001: A PASS ['list_files']  vs  B FAIL ['(text)']" in out


def test_server_problems_detects_wrong_model_and_missing_tool_support() -> None:
    assert server_problems("qwen", ["qwen"], {"supports_tools": True}) == []
    assert server_problems("qwen", [], None) == []
    wrong = server_problems("granite", ["models/gguf/SmolLM3.gguf"], None)
    assert len(wrong) == 1
    assert "not 'granite'" in wrong[0]
    no_tools = server_problems("phi", ["phi"], {"supports_tools": False})
    assert len(no_tools) == 1
    assert "does not support tools" in no_tools[0]


def test_cli_refuses_a_server_serving_another_model(no_call_server, capsys) -> None:
    args = ["run", "--suite", "tool_calling_basic", "--model", "granite", "--base-url"]
    assert main([*args, no_call_server]) == EXIT_USAGE
    assert "not 'granite'" in capsys.readouterr().err


def test_truncated_answers_are_reported() -> None:
    def cut_off(messages, tools) -> ModelResponse:
        return ModelResponse(text="", finish_reason="length")

    report = run_suite(ScriptedBackend(cut_off), load_suite("tool_calling_basic"), limit=2)
    assert report.summary["truncated"] == ["sel-001", "sel-002"]
    assert "WARNING 2 answer(s) hit --max-tokens" in format_summary(report)
