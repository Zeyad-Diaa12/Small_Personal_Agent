"""JSON-RPC handler for what SPA uses on this computer right now (ADR-0058)."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.server import EventServer


class ResourceApi(Protocol):
    def resources(self) -> dict[str, Any]: ...


def register(server: EventServer, app: ResourceApi) -> None:
    server.handle("runtime.resources", lambda p: app.resources())
