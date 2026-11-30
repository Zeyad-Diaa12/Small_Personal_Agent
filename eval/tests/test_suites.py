"""Integrity checks for every bundled suite, so fixture mistakes are caught in CI."""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator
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
def test_expected_arguments_fit_the_tool_schema(name: str) -> None:
    suite = load_suite(name)
    for case in suite.cases:
        if case.expect.kind != "call":
            continue
        assert case.expect.tool is not None
        schema = suite.tools[case.expect.tool].input_schema
        properties = schema.get("properties", {})
        for arg, want in (case.expect.arguments or {}).items():
            assert arg in properties, f"{case.id}: {arg!r} is not a parameter of {case.expect.tool}"
            is_matcher = isinstance(want, dict) and any(k.startswith("$") for k in want)
            if not is_matcher:
                errors = list(Draft202012Validator(properties[arg]).iter_errors(want))
                assert not errors, f"{case.id}: literal {arg}={want!r} violates its schema"


@pytest.mark.parametrize("name", SUITES)
def test_forbidden_tools_exist(name: str) -> None:
    suite = load_suite(name)
    for case in suite.cases:
        for tool in case.expect.forbidden:
            assert tool in suite.tools, f"{case.id}: forbidden tool {tool!r} is not defined"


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
