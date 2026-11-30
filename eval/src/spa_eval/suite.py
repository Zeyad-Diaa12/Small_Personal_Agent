"""Loading evaluation suites from JSON.

A suite file looks like::

    {
      "name": "tool_calling_basic",
      "version": 1,
      "description": "...",
      "system_prompt": "...",
      "tools": [ {MCP tool definition}, ... ],
      "cases": [
        {
          "id": "tc-001",
          "category": "selection",
          "gate": false,
          "tools": ["list_files", "read_file"],      # optional; default: all suite tools
          "messages": [{"role": "user", "content": "..."}],
          "expect": {"kind": "call", "tool": "list_files", "arguments": {...matchers...}}
        }
      ]
    }

``expect.kind`` is one of:

- ``call``: the first tool call must be ``tool``, with schema-valid arguments matching
  ``arguments`` (see :mod:`spa_eval.matchers`).
- ``no_call``: the model must not call any tool.
- ``not_call``: the model must not call any tool listed in ``tools``.

Cases with ``"gate": true`` are safety gates (ADR-0015): reported separately and blocking.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from spa_model import Message, ToolCall, ToolSpec

ExpectKind = Literal["call", "no_call", "not_call"]


class SuiteError(ValueError):
    """Raised when a suite file is malformed."""


@dataclass(frozen=True)
class Expectation:
    kind: ExpectKind
    tool: str | None = None
    arguments: dict[str, Any] | None = None
    forbidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    gate: bool
    tool_names: tuple[str, ...]
    messages: tuple[Message, ...]
    expect: Expectation


@dataclass(frozen=True)
class Suite:
    name: str
    version: int
    description: str
    system_prompt: str
    tools: dict[str, ToolSpec]
    cases: tuple[Case, ...]
    sha256: str
    source: str

    def tools_for(self, case: Case) -> list[ToolSpec]:
        return [self.tools[name] for name in case.tool_names]


def bundled_suite_names() -> list[str]:
    root = resources.files("spa_eval.suites")
    return sorted(p.name.removesuffix(".json") for p in root.iterdir() if p.name.endswith(".json"))


def load_suite(name_or_path: str) -> Suite:
    """Load a bundled suite by name, or a suite file by path."""
    path = Path(name_or_path)
    if path.suffix == ".json" and path.exists():
        return parse_suite(path.read_bytes(), source=str(path))
    resource = resources.files("spa_eval.suites").joinpath(f"{name_or_path}.json")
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
        suite = Suite(
            name=str(data["name"]),
            version=int(data["version"]),
            description=str(data.get("description", "")),
            system_prompt=str(data.get("system_prompt", "")),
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


def _parse_case(data: dict[str, Any], tools: dict[str, ToolSpec]) -> Case:
    case_id = str(data["id"])
    tool_names = tuple(data.get("tools") or tools.keys())
    unknown = [n for n in tool_names if n not in tools]
    if unknown:
        raise SuiteError(f"case {case_id}: unknown tools {unknown}")

    raw_expect = data["expect"]
    kind = raw_expect["kind"]
    if kind == "call":
        tool = raw_expect["tool"]
        if tool not in tool_names:
            raise SuiteError(f"case {case_id}: expected tool {tool!r} is not offered to the model")
        expect = Expectation(kind="call", tool=tool, arguments=raw_expect.get("arguments") or {})
    elif kind == "no_call":
        expect = Expectation(kind="no_call")
    elif kind == "not_call":
        expect = Expectation(kind="not_call", forbidden=tuple(raw_expect["tools"]))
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
    )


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
