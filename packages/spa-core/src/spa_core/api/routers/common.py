"""Shared helpers for JSON-RPC route modules."""

from __future__ import annotations

from typing import Any

from spa_core.api.server import RpcError
from spa_core.storage.secrets import SecretsUnavailable
from spa_core.storage.watches import WatchConflict


def checked(call: Any) -> Any:
    """Run ``call``; turn user-readable refusals into an ``RpcError``."""
    try:
        result = call()
    except WatchConflict as exc:
        raise RpcError(-32602, str(exc), {"current": exc.current}) from exc
    except (ValueError, OSError, SecretsUnavailable) as exc:
        raise RpcError(-32602, str(exc)) from exc
    return {} if result is None else result
