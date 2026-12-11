"""MCP watches (ADR-0060): one user-chosen read-only MCP tool, called with fixed arguments.

The tool must be read-only after the user's risk overrides and must not send anything off the
computer, when the watch is made and before every call. What it returns is outside text: only
its fingerprint and a short excerpt are kept, as data.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from spa_core.policy import effective_risk
from spa_core.services.sensors.base import (
    Reading,
    SensorError,
    TargetRefused,
    contains,
    excerpt,
    fingerprint,
)
from spa_core.tools.base import NeedsUser, Tool, ToolFailed

MAX_RESULT_CHARS = 64_000


class McpSensor:
    kind = "mcp"

    def __init__(
        self,
        find_tool: Callable[[str], Tool | None],
        overrides: Callable[[], dict[str, str]] = dict,
    ) -> None:
        self._find = find_tool
        self._overrides = overrides

    @staticmethod
    def _call(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        name = target.get("tool")
        args = target.get("arguments", {})
        if not isinstance(name, str) or not name.strip():
            raise TargetRefused("An MCP watch needs the tool's name.")
        if not isinstance(args, dict):
            raise TargetRefused("An MCP watch's arguments must be an object.")
        return name.strip(), args

    def tool(self, target: dict[str, Any]) -> tuple[Tool, dict[str, Any]]:
        name, args = self._call(target)
        tool = self._find(name)
        if tool is None or tool.source == "builtin":
            raise TargetRefused(f"No connected MCP server offers {name} now.")
        if effective_risk(tool, args, self._overrides()) != "read_only":
            raise TargetRefused(f"{name} is not read-only, so no watch may call it.")
        if tool.sends_off(args):
            raise TargetRefused(f"{name} sends data off this computer, so no watch may call it.")
        return tool, args

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        self.tool(target)

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        name, args = self._call(target)
        tool = self._find(name)
        return {
            "kind": "mcp",
            "destination": tool.server_identity if tool is not None else "",
            "tool": name,
            "arguments": args,
        }

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        tool, args = self.tool(target)
        try:
            text = str(tool.run(dict(args)))[:MAX_RESULT_CHARS]
        except (ToolFailed, NeedsUser, OSError, ValueError, RuntimeError) as exc:
            raise SensorError(f"{tool.name} failed: {exc}") from exc
        digest = fingerprint("mcp", tool.permission_key, text)
        found = contains(predicate, text)
        new = {"fingerprint": digest, "found": found}
        old = cursor if isinstance(cursor, dict) else {}
        if "fingerprint" not in old or digest == old.get("fingerprint") or not found:
            return Reading(changed=False, cursor=new)
        if predicate.get("contains") and old.get("found") is True:
            return Reading(changed=False, cursor=new)
        return Reading(
            changed=True,
            cursor=new,
            fingerprint=digest,
            title=f"{tool.name} has something new",
            summary=excerpt(text, predicate, 280),
            source_label=f"MCP {tool.source}",
            evidence={"tool": tool.name, "excerpt": excerpt(text, predicate)},
        )
