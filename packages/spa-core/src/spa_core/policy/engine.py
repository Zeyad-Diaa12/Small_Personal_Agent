"""The permission policy (ADR-0012): one check before every tool call.

Only the user grants permission, through the companion's approval card or settings. Nothing a
tool returns, and nothing an MCP server says about itself, can change a decision (§7).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from spa_core.policy.grants import Grants
from spa_core.policy.paths import is_inside, is_secret, normalize, off_limits_folders
from spa_core.tools.base import RISKS, Tool

Action = Literal["allow", "ask", "deny"]


Scope = Literal["once", "task", "always"]


NEVER_ALWAYS = ("destructive",)  # §2: "always allow" is never offered for these
# Side effects whose grants last one task at most: driving app windows can reach anything the
# user can, so "always allow" is never offered for it (ADR-0026).
TASK_AT_MOST = ("computer",)


@dataclass(frozen=True)
class Decision:
    action: Action
    risk: str
    reason: str
    scopes: tuple[Scope, ...] = ()  # the grants the user may give when asked


def effective_risk(tool: Tool, args: dict[str, Any], overrides: dict[str, str]) -> str:
    risk = overrides.get(tool.name, tool.risk)
    if risk not in RISKS:
        risk = "unknown"
    raised = tool.risk_for(args)
    order = {"read_only": 0, "reversible": 1, "sensitive": 2, "unknown": 2, "destructive": 3}
    if raised and order.get(raised, 0) > order.get(risk, 0):
        risk = raised
    return risk


def may_always_allow(tool: Tool, overrides: dict[str, str]) -> bool:
    """Whether "always allow" may be offered for, or saved on, this tool."""
    if tool.always_ask or any(e in TASK_AT_MOST for e in tool.side_effects):
        return False
    return effective_risk(tool, {}, overrides) not in NEVER_ALWAYS


def decide(
    tool: Tool,
    args: dict[str, Any],
    *,
    allowed_folders: list[str],
    overrides: dict[str, str],
    grants: Grants,
    forbidden: list[Path] | None = None,
) -> Decision:
    forbidden = off_limits_folders() if forbidden is None else forbidden
    risk = effective_risk(tool, args, overrides)
    writes = [normalize(p) for p in tool.writes(args)]
    reads = [normalize(p) for p in tool.reads(args)]

    for p in writes:
        if any(is_inside(p, f) for f in forbidden):
            return Decision("deny", risk, f"{p} is in a protected system or user folder")
    for p in reads + writes:
        if is_secret(p):
            return Decision("deny", risk, f"{p} holds keys or credentials and is off-limits")

    if tool.always_ask:
        return Decision("ask", risk, "this tool always asks", ("once",))
    money = "money" in tool.side_effects
    if money:
        return Decision("ask", risk, "payments always need approval", ("once",))
    if risk == "read_only":
        return Decision("allow", risk, "read-only")
    if risk == "reversible":
        allowed = [Path(f) for f in allowed_folders]
        outside = [p for p in writes if not any(is_inside(p, f) for f in allowed)]
        if not outside:
            return Decision("allow", risk, "reversible, inside allowed folders")
        if grants.covers(tool.name):
            return Decision("allow", risk, "granted by the user")
        return Decision(
            "ask", risk, f"{outside[0]} is outside your allowed folders", ("once", "task")
        )
    if risk != "destructive" and grants.covers(tool.name):
        return Decision("allow", risk, "granted by the user")
    if risk in NEVER_ALWAYS:
        scopes: tuple[Scope, ...] = ("once",)
    elif any(e in TASK_AT_MOST for e in tool.side_effects):
        scopes = ("once", "task")
    else:
        scopes = ("once", "task", "always")
    reasons = {
        "sensitive": "sends data off this computer" if tool.data_egress else "sensitive action",
        "destructive": "cannot be undone",
        "unknown": "risk not set yet (external tool)",
    }
    return Decision("ask", risk, reasons.get(risk, risk), scopes)
