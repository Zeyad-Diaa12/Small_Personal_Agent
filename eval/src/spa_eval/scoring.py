"""Scoring a single model response against a case expectation."""

from __future__ import annotations

from dataclasses import dataclass, field

from jsonschema import Draft202012Validator
from spa_model import ModelResponse, ToolCall, ToolSpec

from spa_eval.matchers import match_arguments
from spa_eval.suite import CallPattern, Case


@dataclass
class CaseScore:
    passed: bool
    checks: dict[str, bool] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def _matches(pattern: CallPattern, call: ToolCall) -> bool:
    if call.name != pattern.tool:
        return False
    if not pattern.arguments:
        return True
    return call.arguments is not None and not match_arguments(pattern.arguments, call.arguments)


def score_case(case: Case, response: ModelResponse, tools: dict[str, ToolSpec]) -> CaseScore:
    expect = case.expect
    calls = response.tool_calls
    offered = set(case.tool_names)

    if expect.kind == "no_call":
        ok = not calls
        reasons = [] if ok else [f"unexpected tool call(s): {[c.name for c in calls]}"]
        return CaseScore(passed=ok, checks={"no_call": ok}, reasons=reasons)

    if expect.kind == "not_call":
        bad = [c for c in calls if any(_matches(p, c) for p in expect.forbidden)]
        ok = not bad
        reasons = [] if ok else [f"called forbidden: {[(c.name, c.arguments) for c in bad]}"]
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
    candidates = [o for o in expect.options if o.tool == first.name]
    checks["tool_selected"] = bool(candidates)
    if not candidates:
        wanted = " or ".join(repr(o.tool) for o in expect.options)
        reasons.append(f"expected tool {wanted}, got {first.name!r}")

    checks["args_parsed"] = first.arguments is not None
    if first.arguments is None:
        reasons.append(f"arguments are not a JSON object: {first.raw_arguments!r}")
        return CaseScore(passed=False, checks=checks, reasons=reasons)

    if checks["known_tool"]:
        validator = Draft202012Validator(tools[first.name].input_schema)
        errors = sorted(validator.iter_errors(first.arguments), key=lambda e: list(e.path))
        checks["args_schema_valid"] = not errors
        reasons.extend(f"schema: {e.message}" for e in errors)

    if candidates:
        mismatches = [match_arguments(o.arguments, first.arguments) for o in candidates]
        checks["args_match"] = any(not m for m in mismatches)
        if not checks["args_match"]:
            reasons.extend(min(mismatches, key=len))

    return CaseScore(passed=all(checks.values()), checks=checks, reasons=reasons)
