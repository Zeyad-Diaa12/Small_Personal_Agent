"""Self-improvement learning loop subpackage (ADR-0047, ADR-0048)."""

from spa_core.agent.learning.coordinator import LearningCoordinator
from spa_core.agent.learning.distiller import (
    PreparedDraft,
    prepare_skill_draft,
    validate_draft_text,
)
from spa_core.agent.learning.gate import GateDecision, should_reflect, substantive_tools
from spa_core.agent.learning.reflector import (
    ErrorFixProposal,
    MemoryPatchProposal,
    ReflectionResult,
    SkillActionProposal,
    TaskLessonProposal,
    parse_reflection,
    reflect,
)
from spa_core.agent.learning.trace import TaskTrace, build_trace, scrub_secrets

__all__ = [
    "ErrorFixProposal",
    "GateDecision",
    "LearningCoordinator",
    "MemoryPatchProposal",
    "PreparedDraft",
    "ReflectionResult",
    "SkillActionProposal",
    "TaskLessonProposal",
    "TaskTrace",
    "build_trace",
    "parse_reflection",
    "prepare_skill_draft",
    "reflect",
    "scrub_secrets",
    "should_reflect",
    "substantive_tools",
    "validate_draft_text",
]
