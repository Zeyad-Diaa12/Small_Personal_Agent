"""Deterministic 0-token reflection gatekeeper (ADR-0047 §1).

Filters out trivial 1-step chats and Q&A so local 2B-9B models spend zero extra tokens or latency
unless a task actually produced a recoverable error, user correction, multi-step workflow, or
skill friction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from spa_core.agent.learning.trace import TaskTrace
from spa_core.config import Settings

MIN_WORKFLOW_STEPS = 4
MIN_WORKFLOW_TOOLS = 2

_CORRECTION_CUE = re.compile(
    r"(?i)\b(instead of|don't use|do not use|use \w+ instead|next time|from now on|"
    r"always use|prefer \w+ over|stop using|actually,? use|no,? i meant)\b"
)
_EXPLICIT_SAVE_CUE = re.compile(
    r"(?i)\b(save (?:this|that) as a skill|remember how to do this|"
    r"turn this into a skill|make a skill for this)\b"
)


@dataclass(frozen=True)
class GateDecision:
    run: bool
    reasons: tuple[str, ...] = ()


def should_reflect(trace: TaskTrace, settings: Settings) -> GateDecision:
    """Decide deterministically (0 tokens) whether ``trace`` warrants post-task reflection."""
    if settings.memory_paused or settings.learning_mode == "off":
        return GateDecision(False, ())
    if not trace.completed:
        return GateDecision(False, ())

    reasons: list[str] = []
    if trace.recovered_errors >= 1:
        reasons.append("error_recovery")
    if trace.after_undo_or_reject or _CORRECTION_CUE.search(trace.instruction):
        reasons.append("user_correction")
    if len(trace.steps) >= MIN_WORKFLOW_STEPS and len(trace.distinct_tools) >= MIN_WORKFLOW_TOOLS:
        reasons.append("reusable_workflow")
    if trace.skills_used and trace.failed_steps:
        reasons.append("skill_friction")
    if _EXPLICIT_SAVE_CUE.search(trace.instruction):
        reasons.append("explicit_save")

    return GateDecision(bool(reasons), tuple(reasons))
