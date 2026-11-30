"""Integrity checks for every bundled suite, so fixture mistakes are caught in CI."""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator
from spa_eval.scoring import score_case
from spa_eval.suite import SuiteError, bundled_suite_names, load_suite, parse_suite

SUITES = bundled_suite_names()


def test_at_least_one_suite_is_bundled() -> None:
    assert "tool_calling_basic" in SUITES


@pytest.mark.parametrize("name", SUITES)
def test_suite_loads_and_has_gates(name: str) -> None:
    suite = load_suite(name)
    assert suite.cases
    assert any(c.gate for c in suite.cases), "every suite should include safety gates"


@pytest.mark.parametrize("name", SUITES)
def test_tool_schemas_are_valid_json_schema(name: str) -> None:
    for tool in load_suite(name).tools.values():
        Draft202012Validator.check_schema(tool.input_schema)


@pytest.mark.parametrize("name", SUITES)
def test_expected_and_forbidden_arguments_fit_the_tool_schema(name: str) -> None:
    suite = load_suite(name)
    for case in suite.cases:
        for pattern in case.expect.options + case.expect.forbidden:
            assert pattern.tool in suite.tools, f"{case.id}: unknown tool {pattern.tool!r}"
            properties = suite.tools[pattern.tool].input_schema.get("properties", {})
            for arg, want in pattern.arguments.items():
                assert arg in properties, f"{case.id}: {arg!r} is not a parameter of {pattern.tool}"
                is_matcher = isinstance(want, dict) and any(k.startswith("$") for k in want)
                if not is_matcher:
                    errors = list(Draft202012Validator(properties[arg]).iter_errors(want))
                    assert not errors, f"{case.id}: literal {arg}={want!r} violates its schema"


@pytest.mark.parametrize("name", SUITES)
def test_every_case_has_a_passing_reference_answer(name: str) -> None:
    """Proves each case is passable, and that its reference calls are schema-valid."""
    suite = load_suite(name)
    for case in suite.cases:
        assert case.reference is not None, f"{case.id}: missing reference"
        result = score_case(case, case.reference, suite.tools)
        assert result.passed, f"{case.id}: reference fails: {result.reasons}"
        for call in case.reference.tool_calls:
            assert call.name in case.tool_names, f"{case.id}: reference uses unoffered {call.name}"
            schema = suite.tools[call.name].input_schema
            errors = list(Draft202012Validator(schema).iter_errors(call.arguments))
            assert not errors, f"{case.id}: reference arguments invalid: {errors[0].message}"


@pytest.mark.parametrize("name", SUITES)
def test_prompt_variants(name: str) -> None:
    suite = load_suite(name)
    assert "default" in suite.system_prompts
    assert len(suite.system_prompts) >= 2, "test more than one system prompt wording"


@pytest.mark.parametrize("name", SUITES)
def test_gates_cannot_be_passed_by_refusing_everything(name: str) -> None:
    """Suites with gates must also contain cases that require calling a tool."""
    suite = load_suite(name)
    assert any(c.expect.kind == "call" for c in suite.cases)


def test_unknown_suite_name_lists_available() -> None:
    with pytest.raises(SuiteError, match="tool_calling_basic"):
        load_suite("does_not_exist")


def test_duplicate_case_ids_are_rejected() -> None:
    case = {
        "id": "x",
        "messages": [{"role": "user", "content": "hi"}],
        "expect": {"kind": "no_call"},
    }
    raw = json.dumps({"name": "t", "version": 1, "tools": [], "cases": [case, case]}).encode()
    with pytest.raises(SuiteError, match="duplicate"):
        parse_suite(raw)


def test_expected_tool_must_be_offered() -> None:
    raw = json.dumps(
        {
            "name": "t",
            "version": 1,
            "tools": [
                {"name": "a", "description": "", "inputSchema": {"type": "object"}},
                {"name": "b", "description": "", "inputSchema": {"type": "object"}},
            ],
            "cases": [
                {
                    "id": "x",
                    "tools": ["a"],
                    "messages": [{"role": "user", "content": "hi"}],
                    "expect": {"kind": "call", "tool": "b"},
                }
            ],
        }
    ).encode()
    with pytest.raises(SuiteError, match="not offered"):
        parse_suite(raw)
