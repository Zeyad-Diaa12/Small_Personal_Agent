"""The permission policy (ADR-0012): every tool call is checked here first."""

from spa_core.policy.engine import (
    Decision,
    always_asks,
    decide,
    effective_risk,
    may_always_allow,
)
from spa_core.policy.grants import Grants
from spa_core.policy.rules import RULES
from spa_core.policy.types import PolicyContext, PolicyRule

__all__ = [
    "RULES",
    "Decision",
    "Grants",
    "PolicyContext",
    "PolicyRule",
    "always_asks",
    "decide",
    "effective_risk",
    "may_always_allow",
]
