"""Core value types for SPA's permission policy (ADR-0012)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from spa_core.policy.grants import Grants
from spa_core.tools.base import Given, Tool

Action = Literal["allow", "ask", "deny"]
Scope = Literal["once", "task", "always"]
ToolApproval = Literal["default", "ask", "never"]
# Who started the task (ADR-0057, ADR-0060): the user typing, the user's summon hotkey with a
# selection, or a watch the user set up. Anything else counts as a watch, the strictest.
INITIATORS = ("user", "summon", "watch")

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
    # Details of the agent profile this asks about; a yes covers the ones with a key (ADR-0077).
    gives: tuple[Given, ...] = ()
    # A question for the user in chat before any card: the controller tells the model to ask
    # it the first time, and shows the card if the same call comes back (ADR-0027 note).
    clarify: str | None = None
    clarify_key: str | None = None
    # Why a card asks when the same call comes back after ``clarify``, even for a tool the user
    # always allows: the model was told to ask and did not (ADR-0066). "" = it goes ahead.
    insist: str = ""
    # Name of the policy rule that produced this decision (for audit logs and debugging).
    rule: str = ""


@dataclass(frozen=True)
class PolicyContext:
    """All pre-computed inputs passed to every policy rule in the decision chain."""

    tool: Tool
    args: dict[str, Any]
    risk: str
    key: str
    reads: tuple[Path, ...]
    writes: tuple[Path, ...]
    allowed_folders: tuple[Path, ...]
    forbidden_folders: tuple[Path, ...]
    own_data: Path
    grants: Grants
    mode: str
    tainted: bool
    private: bool
    trusted_sources: frozenset[str]
    user_words: str
    profile_values: tuple[str, ...]
    tool_approval: ToolApproval = "default"
    latest_words: str = ""  # the user's latest message alone
    discovery_request: str = ""  # expiring user request only for fixed service lookups
    # Addresses SPA has seen besides those in ``user_words`` (``policy.addresses`` keys).
    seen_addresses: frozenset[str] = frozenset()
    initiator: str = "user"
    read_text: bool = False
    approved_routine: bool = False
    rehearsal_source: Path | None = None
    attached: tuple[Path, ...] = ()  # files and folders the user attached in this chat


PolicyRule = Callable[[PolicyContext], Decision | None]
