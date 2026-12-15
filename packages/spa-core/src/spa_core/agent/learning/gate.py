"""Deterministic 0-token reflection gatekeeper (ADR-0047 §1, amended 2026-12-14).

Triggers post-task reflection for meaningful new tasks (multi-step workflows or active/external
actions), error recoveries, user corrections, and skill friction — while skipping pure chitchat,
single-step passive inspection lookups, and tasks already covered by a learned lesson or skill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from spa_core.agent.learning.trace import TaskTrace
from spa_core.config import Settings

MIN_WORKFLOW_STEPS = 4
MIN_WORKFLOW_TOOLS = 2
MIN_SUBSTANTIVE_MULTI_STEPS = 2

# Internal harness / trivial lookup / explicit memory tools that carry no new task workflow
# on their own (pure "what time is it?" or "remember X" chats stay 0-token).
_TRIVIAL_TOOLS = frozenset(
    {
        "get_time",
        "find_tools",
        "read_more",
        "recall_chat",
        "ask_user",
        "use_skill",
        "remember",
        "forget",
        "set_profile",
        "set_default",
    }
)

# Single-step passive read/inspection lookups are usually ephemeral one-off queries rather than
# reusable workflows; they only count toward routine learning when combined into a multi-step
# workflow or when an error recovery / user correction happened.
_PASSIVE_INSPECT_TOOLS = frozenset(
    {
        "list_files",
        "file_info",
        "read_file",
        "search_files",
        "find_app",
        "fetch_url",
        "browser_read",
        "browser_tabs",
        "computer__get_window_state",
        "computer__get_desktop_state",
        "computer__screenshot",
    }
)

# High-value signals that bypass routine learning cooldowns and already-covered skips.
URGENT_REASONS = frozenset({"error_recovery", "user_correction", "skill_friction", "explicit_save"})

_CORRECTION_CUE = re.compile(
    r"(?i)\b(instead of|don't use|do not use|use \w+ instead|next time|from now on|"
    r"always use|prefer \w+ over|i prefer|stop using|actually,? use|no,? i meant)\b"
)
_EXPLICIT_SAVE_CUE = re.compile(
    r"(?i)\b(save (?:this|that) as a skill|remember how to do this|"
    r"turn this into a skill|make a skill for this)\b"
)


@dataclass(frozen=True)
class GateDecision:
    run: bool
    reasons: tuple[str, ...] = ()

    @property
    def urgent(self) -> bool:
        return bool(URGENT_REASONS.intersection(self.reasons))


def substantive_tools(trace: TaskTrace) -> set[str]:
    """Distinct successful non-trivial tools executed in ``trace``."""
    return {step.tool for step in trace.steps if step.ok and step.tool not in _TRIVIAL_TOOLS}


def _worth_routine_learning(trace: TaskTrace) -> bool:
    """True when a clean task represents a real action or multi-step workflow, not a 1-step
    passive lookup."""
    substantive = [s for s in trace.steps if s.ok and s.tool not in _TRIVIAL_TOOLS]
    if not substantive:
        return False
    if len(substantive) >= MIN_SUBSTANTIVE_MULTI_STEPS:
        return True
    return substantive[0].tool not in _PASSIVE_INSPECT_TOOLS


def should_reflect(
    trace: TaskTrace,
    settings: Settings,
    *,
    already_covered: bool = False,
) -> GateDecision:
    """Decide deterministically (0 tokens) whether ``trace`` warrants post-task reflection.

    Always reflects on adaptation signals (errors recovered, user corrections, skill friction,
    explicit save). On clean tasks with no friction or correction, skips single-step passive
    lookups as well as tasks already handled cleanly by an installed skill or learned lesson.
    """
    if settings.memory_paused or settings.learning_mode == "off":
        return GateDecision(False, ())
    if not trace.completed:
        return GateDecision(False, ())

    reasons: list[str] = []
    if trace.recovered_errors >= 1:
        reasons.append("error_recovery")
    if trace.after_undo_or_reject or _CORRECTION_CUE.search(trace.instruction):
        reasons.append("user_correction")
    if trace.skills_used and trace.failed_steps:
        reasons.append("skill_friction")
    if _EXPLICIT_SAVE_CUE.search(trace.instruction):
        reasons.append("explicit_save")

    # Already learned and executed smoothly -> do not re-learn or duplicate it.
    if not reasons:
        if trace.skills_used and not trace.failed_steps:
            return GateDecision(False, ())
        if already_covered:
            return GateDecision(False, ())

    if len(trace.steps) >= MIN_WORKFLOW_STEPS and len(trace.distinct_tools) >= MIN_WORKFLOW_TOOLS:
        reasons.append("reusable_workflow")
    if _worth_routine_learning(trace):
        reasons.append("completed_task")

    return GateDecision(bool(reasons), tuple(reasons))
