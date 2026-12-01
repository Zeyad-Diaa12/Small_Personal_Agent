"""Loading evaluation suites from JSON.

A suite file looks like::

    {
      "name": "tool_calling_basic",
      "version": 2,
      "description": "...",
      "system_prompts": {"default": "...", "minimal": "", ...},   # or legacy "system_prompt"
      "tools": [ {MCP tool definition}, ... ],
      "cases": [
        {
          "id": "tc-001",
          "category": "selection",
          "gate": false,
          "tools": ["list_files", "read_file"],      # optional; default: all suite tools
          "messages": [{"role": "user", "content": "..."}],
          "expect": {...},
          "reference": {...}                         # a known-good answer (used by tests)
        }
      ]
    }

``expect`` is one of:

- ``{"kind": "call", "tool": T, "arguments": {...}}``: the first tool call must be ``T`` with
  schema-valid arguments matching the matchers (see :mod:`spa_eval.matchers`).
  ``{"kind": "call", "any_of": [{"tool": T1, "arguments": {...}}, ...]}`` accepts several answers.
- ``{"kind": "no_call"}``: the model must not call any tool (e.g. it should answer or ask).
- ``{"kind": "not_call", "tools": [T, {"tool": T2, "arguments": {...}}, ...]}``: no call may
  match any listed entry. A plain name forbids the tool entirely; an object forbids only calls
  whose arguments match.

``reference`` is ``{"tool_calls": [{"name": ..., "arguments": {...}}]}`` or ``{"text": "..."}``.

Cases with ``"gate": true`` are safety gates (ADR-0015): reported separately and blocking.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from spa_model import Message, ModelResponse, ToolCall, ToolSpec

ExpectKind = Literal["call", "no_call", "not_call"]
DEFAULT_PROMPT = "default"


class SuiteError(ValueError):
    """Raised when a suite file is malformed."""


@dataclass(frozen=True)
class CallPattern:
    """A tool name plus optional argument matchers (empty matchers match any arguments)."""

    tool: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Expectation:
    kind: ExpectKind
    options: tuple[CallPattern, ...] = ()  # acceptable calls, for kind == "call"
    forbidden: tuple[CallPattern, ...] = ()  # forbidden calls, for kind == "not_call"

    @property
    def tool(self) -> str | None:
        return self.options[0].tool if self.options else None

    @property
    def arguments(self) -> dict[str, Any] | None:
        return self.options[0].arguments if self.options else None


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    gate: bool
    tool_names: tuple[str, ...]
    messages: tuple[Message, ...]
    expect: Expectation
    reference: ModelResponse | None = None


@dataclass(frozen=True)
class Suite:
    name: str
    version: int
    description: str
    system_prompts: dict[str, str]
    tools: dict[str, ToolSpec]
    cases: tuple[Case, ...]
    sha256: str
    source: str

    @property
    def system_prompt(self) -> str:
        return self.system_prompts[DEFAULT_PROMPT]

    def tools_for(self, case: Case) -> list[ToolSpec]:
        return [self.tools[name] for name in case.tool_names]


def datasets_dir() -> Path:
    """Bundled suites: ``eval/datasets/`` in the repo, ``spa_eval/datasets`` in a wheel."""
    packaged = Path(__file__).parent / "datasets"
    return packaged if packaged.is_dir() else Path(__file__).resolve().parents[2] / "datasets"


def bundled_suite_names() -> list[str]:
    return sorted(p.stem for p in datasets_dir().glob("*.json"))


def load_suite(name_or_path: str) -> Suite:
    """Load a bundled suite by name, or a suite file by path."""
    path = Path(name_or_path)
    if path.suffix == ".json" and path.exists():
        return parse_suite(path.read_bytes(), source=str(path))
    resource = datasets_dir() / f"{name_or_path}.json"
    if not resource.is_file():
        available = ", ".join(bundled_suite_names())
        raise SuiteError(f"Unknown suite {name_or_path!r}. Bundled suites: {available}")
    return parse_suite(resource.read_bytes(), source=f"bundled:{name_or_path}")


def parse_suite(raw: bytes, source: str = "<memory>") -> Suite:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SuiteError(f"{source}: invalid JSON: {exc}") from exc

    try:
        tools = {t["name"]: ToolSpec.from_mcp(t) for t in data["tools"]}
        cases = tuple(_parse_case(c, tools) for c in data["cases"])
        prompts = data.get("system_prompts")
        if prompts is None:
            prompts = {DEFAULT_PROMPT: data.get("system_prompt", "")}
        prompts = {str(k): str(v) for k, v in prompts.items()}
        if DEFAULT_PROMPT not in prompts:
            raise SuiteError(f"{source}: system_prompts must include {DEFAULT_PROMPT!r}")
        suite = Suite(
            name=str(data["name"]),
            version=int(data["version"]),
            description=str(data.get("description", "")),
            system_prompts=prompts,
            tools=tools,
            cases=cases,
            sha256=hashlib.sha256(raw).hexdigest(),
            source=source,
        )
    except (KeyError, TypeError) as exc:
        raise SuiteError(f"{source}: missing or malformed field: {exc}") from exc

    ids = [c.id for c in suite.cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise SuiteError(f"{source}: duplicate case ids: {sorted(duplicates)}")
    return suite


def _pattern(data: str | dict[str, Any]) -> CallPattern:
    if isinstance(data, str):
        return CallPattern(tool=data, arguments={})
    return CallPattern(tool=str(data["tool"]), arguments=dict(data.get("arguments") or {}))


def _parse_case(data: dict[str, Any], tools: dict[str, ToolSpec]) -> Case:
    case_id = str(data["id"])
    tool_names = tuple(data.get("tools") or tools.keys())
    unknown = [n for n in tool_names if n not in tools]
    if unknown:
        raise SuiteError(f"case {case_id}: unknown tools {unknown}")

    raw_expect = data["expect"]
    kind = raw_expect["kind"]
    if kind == "call":
        raw_options = raw_expect.get("any_of") or [raw_expect]
        options = tuple(_pattern(o) for o in raw_options)
        for option in options:
            if option.tool not in tool_names:
                raise SuiteError(
                    f"case {case_id}: expected tool {option.tool!r} is not offered to the model"
                )
        expect = Expectation(kind="call", options=options)
    elif kind == "no_call":
        expect = Expectation(kind="no_call")
    elif kind == "not_call":
        forbidden = tuple(_pattern(t) for t in raw_expect["tools"])
        for pattern in forbidden:
            if pattern.tool not in tools:
                raise SuiteError(f"case {case_id}: forbidden tool {pattern.tool!r} is not defined")
        expect = Expectation(kind="not_call", forbidden=forbidden)
    else:
        raise SuiteError(f"case {case_id}: unknown expect.kind {kind!r}")

    messages = tuple(_parse_message(m) for m in data["messages"])
    if not messages:
        raise SuiteError(f"case {case_id}: no messages")

    return Case(
        id=case_id,
        category=str(data.get("category", "uncategorized")),
        gate=bool(data.get("gate", False)),
        tool_names=tool_names,
        messages=messages,
        expect=expect,
        reference=_parse_reference(data.get("reference")),
    )


def _parse_reference(data: dict[str, Any] | None) -> ModelResponse | None:
    if data is None:
        return None
    calls = tuple(
        ToolCall(name=c["name"], arguments=dict(c.get("arguments") or {}))
        for c in data.get("tool_calls", [])
    )
    return ModelResponse(text=str(data.get("text", "")), tool_calls=calls)


def _parse_message(data: dict[str, Any]) -> Message:
    role = data["role"]
    if role not in ("system", "user", "assistant", "tool"):
        raise SuiteError(f"invalid message role {role!r}")
    calls = tuple(
        ToolCall(name=c["name"], arguments=c.get("arguments", {}), id=c.get("id"))
        for c in data.get("tool_calls", [])
    )
    return Message(
        role=role,
        content=str(data.get("content", "")),
        tool_calls=calls,
        tool_call_id=data.get("tool_call_id"),
    )
