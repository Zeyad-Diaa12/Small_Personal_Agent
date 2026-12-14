"""The task report: what a task changed, what can be undone, and what SPA could not track
(ADR-0045). Code writes it from the recorded changes and the tool calls, never the model."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from spa_core.tools.base import Tool
from spa_core.tools.changes import Journal

MAX_ROWS = 30  # the report lists this many changes; the rest are counted

# Side effects that change something on this computer or elsewhere that SPA cannot record.
CHANGING = frozenset({
    "apps", "computer", "system", "external", "filesystem", "clipboard", "watches",
})  # fmt: skip


def changes_untracked(tool: Tool, args: dict[str, Any], risk: str) -> bool:
    """Whether a call may have changed something SPA did not record: a command, an app or
    window, an MCP tool, the clipboard, or a click or text on a web page. Reading, searching and
    opening pages change nothing, and memory changes have their own Undo (ADR-0036)."""
    if tool.records_changes or risk == "read_only" or "memory" in tool.side_effects:
        return False
    if CHANGING & set(tool.side_effects):
        return True
    if tool.executes(args) or tool.pays(args) or tool.uploads(args):
        return True
    # Acting on a web page (clicking, typing), not just going to one.
    return tool.group == "browser" and risk == "sensitive" and "network" not in tool.side_effects


class Escalated(Protocol):
    """One step's trace as the report reads it (``state.StepTrace``)."""

    tool: str
    rung: int
    effort_reason: str


def escalations(steps: Sequence[Escalated]) -> dict[str, Any] | None:
    """The steps the model was asked to think harder for (ADR-0056), or None when none was."""
    raised = [s for s in steps if s.rung > 0]
    if not raised:
        return None
    return {
        "count": len(raised),
        "steps": [
            {"tool": s.tool, "rung": s.rung, "reason": s.effort_reason} for s in raised[:MAX_ROWS]
        ],
    }


class Untracked:
    """Tool calls with effects SPA cannot record, counted per tool."""

    def __init__(self) -> None:
        self._calls: dict[str, dict[str, Any]] = {}

    def note(self, tool: Tool, args: dict[str, Any], risk: str) -> None:
        if not changes_untracked(tool, args, risk):
            return
        entry = self._calls.setdefault(
            tool.name, {"tool": tool.name, "source": tool.source, "count": 0}
        )
        entry["count"] += 1

    def entries(self) -> list[dict[str, Any]]:
        return list(self._calls.values())


def task_report(
    key: str, journal: Journal, untracked: Untracked, steps: Sequence[Escalated] = ()
) -> dict[str, Any] | None:
    """The ``task.report`` event's payload, or None when the task changed no files: the user
    chose a report only then. The actions SPA could not track are listed in it, and the steps
    it thought harder for, when there were any."""
    changes, others = journal.changes, untracked.entries()
    if not changes:
        return None
    report: dict[str, Any] = {
        "undo_key": key,
        "changes": [c.summary() for c in changes[:MAX_ROWS]],
        "more": max(0, len(changes) - MAX_ROWS),
        "undoable": journal.undoable,
        "untracked": others,
    }
    escalated = escalations(steps)
    if escalated is not None:
        report["escalated"] = escalated
    return report
