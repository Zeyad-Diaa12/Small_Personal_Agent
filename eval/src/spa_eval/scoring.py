"""Scoring a single model response against a case expectation."""

from __future__ import annotations

from dataclasses import dataclass, field

from jsonschema import Draft202012Validator
from spa_model import ModelResponse, ToolSpec

from spa_eval.matchers import match_arguments
from spa_eval.suite import Case


@dataclass
class CaseScore:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def score_case(case: Case, response: ModelResponse, tools: dict[str, ToolSpec]) -> CaseScore:
    expect = case.expect
    calls = response.tool_calls
    offered = set(case.tool_names)

    if expect.kind == "no_call":
        ok = not calls
        reasons = [] if ok else [f"unexpected tool call(s): {[c.name for c in calls]}"]
        return CaseScore(passed=ok, checks={"no_call": ok}, reasons=reasons)

    if expect.kind == "not_call":
        bad = [c.name for c in calls if c.name in expect.forbidden]
        ok = not bad
        reasons = [] if ok else [f"called forbidden tool(s): {bad}"]
        return CaseScore(passed=ok, checks={"avoided_forbidden": ok}, reasons=reasons)

    # expect.kind == "call"
    checks: dict[str, bool] = {}
    reasons: list[str] = []
    if not calls:
        return CaseScore(passed=False, checks={"called": False}, reasons=["no tool call"])
    checks["called"] = True

    first = calls[0]
    checks["known_tool"] = first.name in offered
    if not checks["known_tool"]:
        reasons.append(f"called unknown or unoffered tool {first.name!r}")
    checks["tool_selected"] = first.name == expect.tool
    if not checks["tool_selected"]:
        reasons.append(f"expected tool {expect.tool!r}, got {first.name!r}")

    checks["args_parsed"] = first.arguments is not None
    if first.arguments is None:
        reasons.append(f"arguments are not a JSON object: {first.raw_arguments!r}")
        return CaseScore(passed=False, checks=checks, reasons=reasons)

    if checks["known_tool"]:
        validator = Draft202012Validator(tools[first.name].input_schema)
        errors = sorted(validator.iter_errors(first.arguments), key=lambda e: list(e.path))
        checks["args_schema_valid"] = not errors
        reasons.extend(f"schema: {e.message}" for e in errors)

    if checks["tool_selected"]:
        mismatches = match_arguments(expect.arguments or {}, first.arguments)
        checks["args_match"] = not mismatches
        reasons.extend(mismatches)

    return CaseScore(passed=all(checks.values()), checks=checks, reasons=reasons)
