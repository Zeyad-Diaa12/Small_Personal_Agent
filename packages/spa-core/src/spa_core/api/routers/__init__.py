"""Domain-scoped JSON-RPC routers (ADR-0013, ADR-0025)."""

from spa_core.api.routers import (
    agent_rpc,
    capabilities_rpc,
    learning_rpc,
    memory_rpc,
    model_rpc,
    resource_rpc,
    settings_rpc,
    watch_rpc,
    web_profile_rpc,
)

__all__ = [
    "agent_rpc",
    "capabilities_rpc",
    "learning_rpc",
    "memory_rpc",
    "model_rpc",
    "resource_rpc",
    "settings_rpc",
    "watch_rpc",
    "web_profile_rpc",
]
