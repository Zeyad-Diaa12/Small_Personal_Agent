"""The permission policy (ADR-0012): one check before every tool call.

Only the user grants permission, through the companion's approval card or settings. Nothing a
tool returns, and nothing an MCP server says about itself, can change a decision (§7).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from spa_core.config.store import data_dir
from spa_core.policy.grants import Grants
from spa_core.policy.paths import off_limits_folders
from spa_core.policy.rules import REFUSALS, RULES
from spa_core.policy.types import (
    NEVER_ALWAYS as NEVER_ALWAYS,
)
from spa_core.policy.types import (
    TASK_AT_MOST as TASK_AT_MOST,
)
from spa_core.policy.types import (
    Action as Action,
)
from spa_core.policy.types import (
    Decision as Decision,
)
from spa_core.policy.types import (
    PolicyContext as PolicyContext,
)
from spa_core.policy.types import (
    PolicyRule as PolicyRule,
)
from spa_core.policy.types import (
    Scope as Scope,
)
from spa_core.shared.paths import normalize
from spa_core.tools.base import RISKS, Tool


def effective_risk(tool: Tool, args: dict[str, Any], overrides: dict[str, str]) -> str:
    risk = overrides.get(tool.permission_key, tool.risk)
    if risk not in RISKS:
        risk = "unknown"
    if tool.risk == "destructive":  # a setting can raise a risk, never lower this one (ADR-0073)
        risk = tool.risk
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


def always_asks(tool: Tool) -> str | None:
    """Why every call of this tool asks, whatever is set for it (ADR-0073): by its nature it
    pays, runs code or gives the user's details away. ``None`` when that depends on the call,
    such as a click that pays."""
    if "money" in tool.side_effects:
        return "it can pay money"
    if "profile" in tool.side_effects:
        return "it gives your saved details to a website"
    # A predicate that reads the arguments finds nothing in an empty call, so yes means always.
    if tool.executes({}):
        return "it can run programs or code"
    return None


class Refused(ValueError):
    """A call denied on the paths the model wrote, before its tool opened anything."""

    def __init__(self, decision: Decision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


def prepare_checked(tool: Tool, args: dict[str, Any]) -> dict[str, Any]:
    """``tool.prepare``, run only once the refusal rules passed the paths the model wrote
    (ADR-0073). Every call is prepared here; ``decide`` then judges each file found."""
    written = tool.shown_args(args)  # ``_`` notes are for ``prepare`` to make, not the model
    ctx = PolicyContext(
        tool=tool,
        args=written,
        risk=tool.risk,
        key=tool.permission_key,
        reads=tuple(normalize(p) for p in tool.reads(written)),
        writes=tuple(normalize(p) for p in tool.writes(written)),
        allowed_folders=(),
        forbidden_folders=tuple(off_limits_folders()),
        own_data=data_dir(),
        grants=Grants(),
        mode="manual",
        tainted=False,
        private=False,
        trusted_sources=frozenset(),
        user_words="",
        profile_values=(),
    )
    for rule in REFUSALS:
        if decision := rule(ctx):
            raise Refused(replace(decision, rule=rule.__name__))
    return tool.prepare(args)


def decide(
    tool: Tool, args: dict[str, Any], *, approved_routine: bool = False, **kw: Any
) -> Decision:
    """Evaluate ``RULES`` in priority order, plus the tool's one-time steer from the user's
    words (ADR-0042 note): nothing it denies is steered, and the new-file question comes first."""
    chosen = kw.pop("chosen_apps", "")  # the user's default apps (ADR-0044) count as named
    latest = kw.pop("latest_words", None)  # the user's latest message alone
    words = kw.get("user_words", "")
    latest = words if latest is None else latest
    decision = _evaluate(tool, args, latest_words=latest, approved_routine=approved_routine, **kw)
    if decision.action == "deny" or decision.clarify:
        return decision
    hint = tool.steer(args, f"{words}\n{chosen}", latest)
    if hint is None:
        return decision
    clarify, key, *insist = hint
    return replace(decision, clarify=clarify, clarify_key=key, insist="".join(insist))


def _evaluate(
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
    latest_words: str = "",
    discovery_request: str = "",
    seen_addresses: frozenset[str] = frozenset(),
    profile_values: tuple[str, ...] = (),
    tool_approvals: dict[str, str] | None = None,
    initiator: str = "user",
    read_text: bool = False,
    approved_routine: bool = False,
    rehearsal_source: Path | None = None,
    attached: tuple[Path, ...] = (),
) -> Decision:
    risk = effective_risk(tool, args, overrides)
    key = tool.permission_key
    raw_override = (tool_approvals or {}).get(key, "default")
    tool_approval = raw_override if raw_override in ("ask", "never") else "default"
    # "Always" counts only where it may be offered: a hand-edited config.json cannot grant it
    # for computer use or always-ask tools (destructive tools are checked by ask_destructive).
    if key in grants.always and not may_always_allow(tool, overrides):
        grants = Grants(always=grants.always - {key}, task=grants.task)

    ctx = PolicyContext(
        tool=tool,
        args=args,
        risk=risk,
        key=key,
        reads=tuple(normalize(p) for p in tool.reads(args)),
        writes=tuple(normalize(p) for p in tool.writes(args)),
        allowed_folders=tuple(Path(f) for f in allowed_folders),
        forbidden_folders=tuple(off_limits_folders() if forbidden is None else forbidden),
        own_data=data_dir() if own_data is None else own_data,
        grants=grants,
        mode=mode,
        tainted=tainted,
        private=private,
        trusted_sources=trusted_sources,
        user_words=user_words,
        latest_words=latest_words,
        discovery_request=discovery_request,
        seen_addresses=seen_addresses,
        profile_values=profile_values,
        tool_approval=tool_approval,
        initiator=initiator,
        read_text=read_text,
        approved_routine=approved_routine,
        rehearsal_source=rehearsal_source,
        attached=attached,
    )
    for rule in RULES:
        decision = rule(ctx)
        if decision is not None:
            return replace(decision, rule=rule.__name__)
    raise AssertionError("RULES must end with a catch-all decision rule")
