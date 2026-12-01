"""The permission policy (ADR-0012): one check before every tool call.

Only the user grants permission, through the companion's approval card or settings. Nothing a
tool returns, and nothing an MCP server says about itself, can change a decision (§7).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from spa_core.tools import RISKS, Tool

Action = Literal["allow", "ask", "deny"]
Scope = Literal["once", "task", "always"]
NEVER_ALWAYS = ("destructive",)  # §2: "always allow" is never offered for these


@dataclass(frozen=True)
class Decision:
    action: Action
    risk: str
    reason: str
    scopes: tuple[Scope, ...] = ()  # the grants the user may give when asked


@dataclass
class Grants:
    """Grants the user gave. ``always`` is saved in settings; ``task`` lasts one task."""

    always: set[str] = field(default_factory=set)
    task: set[str] = field(default_factory=set)

    def covers(self, tool: str) -> bool:
        return tool in self.always or tool in self.task


def off_limits_folders() -> list[Path]:
    """System folders and other users' data, always off-limits for changes (§3)."""
    if sys.platform == "win32":
        env = os.environ
        roots = [
            env.get("SystemRoot", r"C:\Windows"),
            env.get("ProgramFiles", r"C:\Program Files"),
            env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            env.get("ProgramData", r"C:\ProgramData"),
        ]
    else:
        roots = ["/bin", "/boot", "/etc", "/lib", "/sbin", "/usr", "/var", "/System", "/Library"]
    paths = [Path(r) for r in roots]
    users = Path.home().parent
    paths += (
        [p for p in users.iterdir() if p.is_dir() and p != Path.home()] if users.is_dir() else []
    )
    return paths


SECRET_NAMES = (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "id_rsa", "id_ed25519", ".netrc",
    ".git-credentials", ".pgpass", "gh",  # gh: ~/.config/gh
)  # fmt: skip
# Browser profiles hold cookies and saved passwords.
SECRET_SUBPATHS = (
    ("google", "chrome", "user data"), ("microsoft", "edge", "user data"),
    ("mozilla", "firefox", "profiles"), ("bravesoftware",),
)  # fmt: skip


def _is_secret(path: Path) -> bool:
    """Checks the canonical path, so ``..``, links and ``.ssh.`` spellings cannot slip past."""
    for p in (path, path.resolve(strict=False)):
        parts = [part.casefold().rstrip(" .") for part in p.parts]
        if any(part in SECRET_NAMES for part in parts if part != "gh") or (
            "gh" in parts and ".config" in parts
        ):
            return True
        joined = "/".join(parts)
        if any("/".join(sub) in joined for sub in SECRET_SUBPATHS):
            return True
    return False


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(folder.resolve(strict=False))
    except ValueError:
        return False
    return True


def _norm(value: str) -> Path:
    return Path(value).expanduser()


def effective_risk(tool: Tool, args: dict[str, Any], overrides: dict[str, str]) -> str:
    risk = overrides.get(tool.name, tool.risk)
    if risk not in RISKS:
        risk = "unknown"
    raised = tool.risk_for(args)
    order = {"read_only": 0, "reversible": 1, "sensitive": 2, "unknown": 2, "destructive": 3}
    if raised and order.get(raised, 0) > order.get(risk, 0):
        risk = raised
    return risk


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
    writes = [_norm(p) for p in tool.writes(args)]
    reads = [_norm(p) for p in tool.reads(args)]

    for p in writes:
        if any(_inside(p, f) for f in forbidden):
            return Decision("deny", risk, f"{p} is in a protected system or user folder")
    for p in reads + writes:
        if _is_secret(p):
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
        outside = [p for p in writes if not any(_inside(p, f) for f in allowed)]
        if not outside:
            return Decision("allow", risk, "reversible, inside allowed folders")
        if grants.covers(tool.name):
            return Decision("allow", risk, "granted by the user")
        return Decision(
            "ask", risk, f"{outside[0]} is outside your allowed folders", ("once", "task")
        )
    if risk != "destructive" and grants.covers(tool.name):
        return Decision("allow", risk, "granted by the user")
    scopes: tuple[Scope, ...] = ("once",) if risk in NEVER_ALWAYS else ("once", "task", "always")
    reasons = {
        "sensitive": "sends data off this computer" if tool.data_egress else "sensitive action",
        "destructive": "cannot be undone",
        "unknown": "risk not set yet (external tool)",
    }
    return Decision("ask", risk, reasons.get(risk, risk), scopes)
