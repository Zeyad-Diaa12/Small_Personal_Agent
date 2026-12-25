"""Deterministic post-step verifier for high-impact built-in tools (ADR-0046).

Checks real local state (disk existence, folder creation, move completion) in zero tokens right
after a tool reports success so silent mistakes are caught immediately.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from spa_core.shared.text import NO_CHANGE_MARK
from spa_core.tools.base import Tool

# What a press chooses, so that the next Delete means that item.
ITEMS = frozenset({"ListItem", "TreeItem", "option", "listitem", "treeitem"})


def commit_scope(tool: Tool, args: dict[str, Any]) -> str | None:
    """A newly numbered submit button can still perform the same external operation. Deleting is
    one operation per item: the button's own row, where it has one."""
    if tool.server_identity or not tool.name.startswith(("computer__", "browser_")):
        return None
    if args.get("_commit") not in ("send", "delete", "payment"):
        return None
    return repr(
        (
            args.get("_site"),
            args.get("_app"),
            args.get("pid"),
            args.get("window_id"),
            args["_commit"],
            args.get("_item") if args["_commit"] == "delete" else None,
        )
    )


def chosen_item(tool: Tool, args: dict[str, Any], result: str) -> tuple[str, str] | None:
    """The item this press chose, after the scope of a Delete button there that has no row of its
    own: from now on that button means this item. Only its kind and name count, because the rest
    changes with the window."""
    chosen = args.get("_selection") or ()
    at = next((i for i, part in enumerate(chosen) if part in ITEMS), None)
    if at is None or unchanged_click(tool.name, result):
        return None
    site = {} if tool.name.startswith("computer__") else {"_site": tool.sends_to(args)}
    scope = commit_scope(tool, {**args, **site, "_commit": "delete", "_item": None})
    return (scope, repr(chosen[at : at + 2])) if scope else None


def requires_receipt(tool: Tool, args: dict[str, Any], risk: str) -> bool:
    """A call may have changed something outside SPA's independently checkable state."""
    if tool.server_identity:
        return tool.risk != "read_only" and risk != "read_only" and not tool.declared_read
    return commit_scope(tool, args) is not None


def unchanged_click(name: str, result: str) -> bool:
    return name in ("computer__click", "browser_click") and NO_CHANGE_MARK in result


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    detail: str = ""

    def error_text(self, output: str) -> str:
        """The step's error: what was checked, then what the tool itself said."""
        return f"Error: {self.detail}\nWhat the tool said: {output}"


def _abs_path(value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    p = Path(value)
    return p if p.is_absolute() else None


def verify_step(tool: Tool, args: dict[str, Any], result: str) -> VerificationResult:
    """Verify real post-conditions after ``tool`` reported success.

    Returns ``VerificationResult(True)`` for tools without a deterministic local post-condition.
    """
    if tool.source != "builtin":
        return VerificationResult(True)

    name = tool.name
    if name in ("write_file", "append_to_file"):
        path = _abs_path(args.get("path"))
        if path is not None and not path.is_file():
            return VerificationResult(
                False,
                f"Verification failed: {name} reported success, but {path} does not exist on disk.",
            )
        return VerificationResult(True)

    if name == "create_folder":
        path = _abs_path(args.get("path"))
        if path is not None and not path.is_dir():
            return VerificationResult(
                False,
                f"Verification failed: create_folder reported success, but {path} is not a folder.",
            )
        return VerificationResult(True)

    if name == "delete_file":
        path = _abs_path(args.get("path"))
        if path is not None and path.exists():
            return VerificationResult(
                False,
                f"Verification failed: delete_file reported success, but {path} still exists.",
            )
        return VerificationResult(True)

    if name in ("copy_file", "move_file"):
        src = _abs_path(args.get("source"))
        dest = _abs_path(args.get("destination"))
        if dest is not None:
            # Prepared arguments already name the final path, which is a folder after moving
            # one; raw arguments may name the folder the item went into.
            if src is not None and not args.get("_prepared") and dest.is_dir():
                dest = dest / src.name
            if not dest.exists():
                return VerificationResult(
                    False,
                    f"Verification failed: {name} reported success, but {dest} does not exist.",
                )
            if name == "move_file" and src is not None and src.exists():
                try:
                    same = src.resolve() == dest.resolve()
                except OSError:
                    same = str(src).casefold() == str(dest).casefold()
                if not same:
                    return VerificationResult(
                        False,
                        f"Verification failed: move_file reported success, but {src} still exists.",
                    )
        return VerificationResult(True)

    # run_command needs no check here: it already fails on a non-zero exit code, and a finished
    # command's output may itself mention another program's exit code.
    return VerificationResult(True)
