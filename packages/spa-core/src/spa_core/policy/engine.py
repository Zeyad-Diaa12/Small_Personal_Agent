"""The permission policy (ADR-0012): one check before every tool call.

Only the user grants permission, through the companion's approval card or settings. Nothing a
tool returns, and nothing an MCP server says about itself, can change a decision (§7).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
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
from spa_core.policy.private_text import mentions, names_path, own_words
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
    # A question for the user in chat before any card: the controller tells the model to ask
    # it the first time, and shows the card if the same call comes back (ADR-0027 note).
    clarify: str | None = None
    clarify_key: str | None = None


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


def decide(tool: Tool, args: dict[str, Any], **kw: Any) -> Decision:
    """``_decide``, plus the tool's one-time steer from the user's words (ADR-0042 note):
    nothing it denies is steered, and the new-file question comes first."""
    chosen = kw.pop("chosen_apps", "")  # the user's default apps (ADR-0044) count as named
    decision = _decide(tool, args, **kw)
    if decision.action == "deny" or decision.clarify:
        return decision
    hint = tool.steer(args, f"{kw.get('user_words', '')}\n{chosen}")
    if hint is None:
        return decision
    return replace(decision, clarify=hint[0], clarify_key=hint[1])


def _decide(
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
    private: bool = False,
    user_words: str = "",
    profile_values: tuple[str, ...] = (),
) -> Decision:
    """Allow, ask or deny one call. In this order (ADR-0027, ADR-0041):

    1. deny: protected folders (system, other users), SPA's own data (read or written) and
       secrets;
    2. ask, once only, in both modes: payments, anything that can run code, deleting and
       overwriting, and uploads after the chat read text written by others;
    3. sending data off the computer after the chat read text written by others asks when
       the user's own data could go with it: the chat also read it (``private``), or the call
       holds an About you value or saved fact. Text the user wrote themselves never asks. A
       "task" grant covers one site or app (both modes, even with a tool grant);
    4. memory changes: allow (the chat shows Undo), but ask once the chat read text written
       by others (ADR-0036);
    5. Auto mode: allow, except unknown-risk tools of a server the user did not trust, and
       always-ask tools after the chat read text written by others;
    6. Manual mode: by risk, folders and the user's grants (ADR-0012).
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

    if "money" in tool.side_effects or tool.pays(args):
        return Decision("ask", risk, "payments always need approval", ("once",))
    if tool.executes(args):
        return Decision("ask", risk, "it can run programs or code, so it always asks", ("once",))
    if any(is_autostart(p) for p in writes):
        return Decision(
            "ask", risk, "files there run on their own later, so it always asks", ("once",)
        )
    if risk == "destructive":
        # The card says where the old file goes (ADR-0045); it asks either way.
        undoable = tool.undoable(args)
        where = (
            "; the old file goes to the Recycle Bin, so it can be undone" if undoable
            else "; this drive has no Recycle Bin, so it cannot be undone" if undoable is False
            else ""
        )  # fmt: skip
        return Decision("ask", risk, f"deleting or overwriting asks every time{where}", ("once",))
    # A name and a place SPA chose itself: the user is asked in chat first, then by a card,
    # in both modes (ADR-0027 note).
    for p in map(normalize, tool.creates(args)):
        if not p.exists() and not names_path(p, user_words):
            return Decision(
                "ask", risk,
                f"you did not say to call it {p.name} or to save it in {p.parent}",
                ("once",),
                clarify=(
                    f"Not created yet: ask the user what to call it and which folder to save "
                    f"it in. You could suggest {p.name} in {p.parent}. Create it once they "
                    "answer."
                ),
                clarify_key=f"create:{str(p).casefold()}",
            )  # fmt: skip
    if tainted and tool.uploads(args):
        return Decision(
            "ask", risk, "this chat read text from outside SPA, and this uploads a file",
            ("once",),
        )  # fmt: skip
    if (
        tainted
        and tool.sends_off(args)
        and _may_carry_own_data(tool, args, private, user_words, profile_values)
    ):
        target = tool.sends_to(args)
        if target:
            key = target if target.startswith("site:") else f"typing:{target}"
            name = target.removeprefix("site:")
            if key in grants.task:
                return Decision("allow", risk, f"you allowed {name} for this task")
            return Decision(
                "ask", risk,
                f"this chat read text from outside SPA and your own data, and {name} can send"
                " what is typed into it",
                ("once", "task"), grant=key,
            )  # fmt: skip
        return Decision(
            "ask", risk,
            "this chat read text from outside SPA and your own data, and this sends data off"
            " the computer",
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
        if tainted and tool.always_ask:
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
    sensitive = (
        "sends data off this computer" if tool.data_egress
        else "it starts a program on this computer" if "apps" in tool.side_effects
        else "sensitive action"
    )  # fmt: skip
    reasons = {
        "sensitive": sensitive,
        "destructive": "cannot be undone",
        "unknown": "risk not set yet (external tool)",
    }
    return Decision("ask", risk, reasons.get(risk, risk), scopes)


def _texts(value: Any) -> list[str]:
    """Every non-blank string in a call's arguments, however deep (lists of steps, objects)."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list | tuple):
        return [t for v in value for t in _texts(v)]
    return []


def _may_carry_own_data(
    tool: Tool,
    args: dict[str, Any],
    private: bool,
    user_words: str,
    profile_values: tuple[str, ...],
) -> bool:
    """Whether a sending call could carry the user's own data (ADR-0041)."""
    shown = {k: v for k, v in args.items() if not k.startswith("_")}
    typed = tool.typed(args)
    # The user's own words are exempt only when they are all the text the call carries.
    if _texts(shown) == [typed] and own_words(typed, user_words):
        return False
    return private or mentions(json.dumps(shown, ensure_ascii=False, default=str), profile_values)
