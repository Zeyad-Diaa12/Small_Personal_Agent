"""The permission policy (ADR-0012): one check before every tool call.

Only the user grants permission, through the companion's approval card or settings. Nothing a
tool returns, and nothing an MCP server says about itself, can change a decision (§7).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from spa_core.config.store import data_dir
from spa_core.policy.grants import Grants
from spa_core.policy.paths import (
    is_autostart,
    is_inside,
    is_secret,
    normalize,
    off_limits_folders,
)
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
    # What a "task" grant covers, when not the whole tool: typing into one app.
    grant: str | None = None


def effective_risk(tool: Tool, args: dict[str, Any], overrides: dict[str, str]) -> str:
    risk = overrides.get(tool.permission_key, tool.risk)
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
    mode: str = "manual",
    tainted: bool = False,
    trusted_sources: frozenset[str] = frozenset(),
    own_data: Path | None = None,
) -> Decision:
    """Allow, ask or deny one call. In this order (ADR-0027):

    1. deny: protected folders (system, other users), SPA's own data (read or written) and
       secrets;
    2. ask, once only: payments, anything that can run code, and, once the chat has read
       text written by others, anything that sends data off the computer (both modes, even
       with a grant: such text could have the model send what it read elsewhere);
    3. memory changes: allow (the chat shows Undo), but ask once the chat read text written
       by others (ADR-0036);
    4. Auto mode: allow, except unknown-risk tools of a server the user did not trust, and
       things that cannot be undone (or always-ask tools) after the chat read text written
       by others;
    5. Manual mode: by risk, folders and the user's grants (ADR-0012).
    """
    forbidden = off_limits_folders() if forbidden is None else forbidden
    risk = effective_risk(tool, args, overrides)
    writes = [normalize(p) for p in tool.writes(args)]
    reads = [normalize(p) for p in tool.reads(args)]

    for p in writes:
        if any(is_inside(p, f) for f in forbidden):
            return Decision("deny", risk, f"{p} is in a protected system or user folder")
    own = data_dir() if own_data is None else own_data
    for p in reads + writes:
        if is_secret(p):
            return Decision("deny", risk, f"{p} holds keys or credentials and is off-limits")
        # Settings (MCP keys), chats, memory and the audit log: shown in Settings, never to the
        # model, so a page it read cannot get them sent anywhere.
        if is_inside(p, own):
            return Decision("deny", risk, "SPA's own settings, chats and memory are off-limits")
    # "Always" counts only where it may be offered: a hand-edited config.json cannot grant it
    # for computer use or always-ask tools (destructive tools are checked below).
    key = tool.permission_key
    if key in grants.always and not may_always_allow(tool, overrides):
        grants = Grants(always=grants.always - {key}, task=grants.task)

    if "money" in tool.side_effects:
        return Decision("ask", risk, "payments always need approval", ("once",))
    if tool.executes(args):
        return Decision("ask", risk, "it can run programs or code, so it always asks", ("once",))
    if any(is_autostart(p) for p in writes):
        return Decision(
            "ask", risk, "files there run on their own later, so it always asks", ("once",)
        )
    if tainted and tool.sends_off(args):
        app = tool.sends_to(args)
        if app:
            key = f"typing:{app}"
            if key in grants.task:
                return Decision("allow", risk, f"you allowed typing into {app} for this task")
            return Decision(
                "ask", risk,
                f"this chat read text from outside SPA, and {app} can send what is typed into it",
                ("once", "task"), grant=key,
            )  # fmt: skip
        return Decision(
            "ask", risk,
            "this chat read text from outside SPA, and this sends data off the computer",
            ("once",),
        )  # fmt: skip
    # Memory changes (ADR-0036): shown in the chat with Undo, so no card, until the chat read
    # text written by others, which could try to plant a lasting fact.
    # Taint is checked first, so a risk the user raised can't open a way around it.
    if "memory" in tool.side_effects and risk != "read_only":
        if tainted:
            return Decision(
                "ask", risk,
                "this chat read text from outside SPA, so changes to memory ask first",
                ("once",),
            )  # fmt: skip
        if risk == "reversible":
            return Decision("allow", risk, "a memory change the user can undo")
    if mode == "auto":
        untrusted_unknown = (
            risk == "unknown"
            and (bool(tool.server_identity) or tool.source != "builtin")
            and (tool.server_identity or tool.source) not in trusted_sources
        )
        allowed = [Path(f) for f in allowed_folders]
        outside = [p for p in writes if not any(is_inside(p, f) for f in allowed)]
        if tainted and (risk == "destructive" or tool.always_ask or outside):
            return Decision(
                "ask", risk, "this chat read text from outside SPA (web, apps or clipboard)",
                ("once",),
            )  # fmt: skip
        if not untrusted_unknown:
            return Decision("allow", risk, "auto mode")
    if tool.always_ask:
        return Decision("ask", risk, "this tool always asks", ("once",))
    if risk == "read_only":
        return Decision("allow", risk, "read-only")
    if risk == "reversible":
        allowed = [Path(f) for f in allowed_folders]
        outside = [p for p in writes if not any(is_inside(p, f) for f in allowed)]
        if not outside:
            return Decision("allow", risk, "reversible, inside allowed folders")
        if grants.covers(key):
            return Decision("allow", risk, "granted by the user")
        return Decision(
            "ask", risk, f"{outside[0]} is outside your allowed folders", ("once", "task")
        )
    if risk != "destructive" and grants.covers(key):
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
