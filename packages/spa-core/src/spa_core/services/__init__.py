"""Application domain services wired by ``spa_core.app.Application``."""

from spa_core.services.browser_service import BrowserService
from spa_core.services.learning_service import LearningService
from spa_core.services.mcp_service import McpService
from spa_core.services.model_service import ModelService
from spa_core.services.setup_service import InferenceSetupService
from spa_core.services.skill_service import SkillService

__all__ = [
    "BrowserService",
    "InferenceSetupService",
    "LearningService",
    "McpService",
    "ModelService",
    "SkillService",
]
