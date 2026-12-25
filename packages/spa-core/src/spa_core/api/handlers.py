"""The companion's JSON-RPC methods (ADR-0013 §2): delegates to domain routers."""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol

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
from spa_core.api.server import EventServer


class Services(
    agent_rpc.AgentApi,
    settings_rpc.SettingsApi,
    memory_rpc.MemoryApi,
    model_rpc.ModelApi,
    capabilities_rpc.CapabilitiesApi,
    learning_rpc.LearningApi,
    resource_rpc.ResourceApi,
    watch_rpc.WatchApi,
    web_profile_rpc.WebProfileApi,
    Protocol,
):
    """Intersection of the focused router protocols (ISP)."""


class RpcHandlers:
    """Registers all domain RPC routers against ``EventServer``."""

    def __init__(self, app: Services) -> None:
        self._app = app
        self._chat_lock = RLock()

    def register(self, server: EventServer) -> None:
        agent_rpc.register(server, self._app, self._chat_lock)
        settings_rpc.register(server, self._app)
        memory_rpc.register(server, self._app)
        model_rpc.register(server, self._app)
        capabilities_rpc.register(server, self._app)
        learning_rpc.register(server, self._app)
        resource_rpc.register(server, self._app)
        watch_rpc.register(server, self._app, self._chat_lock)
        web_profile_rpc.register(server, self._app)

    # Direct helper methods kept for callers and tests using RpcHandlers directly.
    def profile(self) -> dict[str, Any]:
        return memory_rpc.profile_response(self._app.memory)

    def tools_list(self) -> dict[str, Any]:
        return settings_rpc.tools_list(self._app)

    def settings_snapshot(self) -> dict[str, Any]:
        return settings_rpc.settings_snapshot(self._app)

    def settings_set(self, params: dict[str, Any]) -> dict[str, Any]:
        return settings_rpc.settings_set(self._app, params)

    def settings_patch(self, params: dict[str, Any]) -> dict[str, Any]:
        return settings_rpc.settings_patch(self._app, params)

    def set_approval_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        return settings_rpc.set_approval_mode(self._app, params)

    def computer_status(self) -> dict[str, Any]:
        return capabilities_rpc.computer_status(self._app)
