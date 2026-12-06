"""The companion connection (ADR-0013): JSON-RPC 2.0 over a locked-down localhost WebSocket.

- binds to 127.0.0.1 only, on a random free port;
- a per-session random token must be the first message (never in the URL);
- connections with a browser ``Origin`` header are refused unless it is the companion's;
- size and rate limits; malformed messages close the connection.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

SCHEMA = "spa.events/1"
MAX_MESSAGE_BYTES = 4 * 1024 * 1024  # room for up to 4 attached images (ADR-0049)
RATE_MESSAGES, RATE_WINDOW_S = 40, 10.0
AUTH_TIMEOUT_S = 5.0
# Tauri 2 serves the companion from these origins (Windows, macOS/Linux).
COMPANION_ORIGINS = ["http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"]
DEV_ORIGINS = ["http://localhost:1420", "http://127.0.0.1:1420"]

Handler = Callable[[dict[str, Any]], Any]
log = logging.getLogger("spa.server")


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class EventServer:
    def __init__(self, token: str, session_id: str, *, dev: bool = False) -> None:
        self._token = token
        self.session_id = session_id
        self._origins: list[Any] = [None, *COMPANION_ORIGINS, *(DEV_ORIGINS if dev else [])]
        self._handlers: dict[str, Handler] = {}
        self._clients: set[ServerConnection] = set()
        self._sending: set[asyncio.Future[None]] = set()
        self._seq = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: Server | None = None
        self.port = 0
        self.on_auth_failure: Callable[[str], object] = lambda reason: None

    def handle(self, method: str, fn: Handler) -> None:
        self._handlers[method] = fn

    # ---- events (thread-safe) --------------------------------------------------------------
    def emit(self, method: str, params: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._broadcast, method, params)

    def _broadcast(self, method: str, params: dict[str, Any]) -> None:
        self._seq += 1
        message = json.dumps(
            {
                "jsonrpc": "2.0",
                "method": method,
                "params": {
                    "schema": SCHEMA,
                    "seq": self._seq,
                    "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                    "session_id": self.session_id,
                    **params,
                },
            },
            ensure_ascii=False,
        )
        for client in list(self._clients):
            task = asyncio.ensure_future(_send(client, message))
            self._sending.add(task)
            task.add_done_callback(self._sending.discard)

    @property
    def token(self) -> str:
        return self._token

    @property
    def seq(self) -> int:
        return self._seq

    # ---- serving ---------------------------------------------------------------------------
    async def start(self, port: int = 0) -> int:
        self._loop = asyncio.get_running_loop()
        self._server = await serve(
            self._connection, "127.0.0.1", port, origins=self._origins,
            max_size=MAX_MESSAGE_BYTES, compression=None, server_header=None,
        )  # fmt: skip
        sock = next(iter(self._server.sockets))
        self.port = int(sock.getsockname()[1])
        return self.port

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _connection(self, ws: ServerConnection) -> None:
        if not await self._authenticate(ws):
            return
        self._clients.add(ws)
        stamps: list[float] = []
        try:
            async for raw in ws:
                now = time.monotonic()
                stamps = [t for t in stamps if now - t < RATE_WINDOW_S] + [now]
                if len(stamps) > RATE_MESSAGES:
                    await ws.close(1008, "rate limit")
                    return
                reply = await self._dispatch(raw)
                if reply is None:
                    await ws.close(1003, "malformed message")
                    return
                await ws.send(json.dumps(reply, ensure_ascii=False))
        except ConnectionClosed:
            pass
        finally:
            self._clients.discard(ws)

    async def _authenticate(self, ws: ServerConnection) -> bool:
        try:
            raw = await asyncio.wait_for(ws.recv(), AUTH_TIMEOUT_S)
            msg = json.loads(raw)
            token = msg.get("params", {}).get("token", "")
            ok = (
                msg.get("method") == "auth"
                and isinstance(token, str)
                and hmac.compare_digest(token.encode(), self._token.encode())
            )
        except (TimeoutError, json.JSONDecodeError, AttributeError, ConnectionClosed):
            ok, msg = False, {}
        if not ok:
            self.on_auth_failure("bad or missing token")
            await ws.close(1008, "authentication failed")
            return False
        await ws.send(
            json.dumps(
                {"jsonrpc": "2.0", "id": msg.get("id"),
                 "result": {"schema": SCHEMA, "session_id": self.session_id, "seq": self._seq}}
            )
        )  # fmt: skip
        return True

    async def _dispatch(self, raw: str | bytes) -> dict[str, Any] | None:
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            return None
        rid = msg.get("id")
        params = msg.get("params") or {}
        handler = self._handlers.get(str(msg["method"]))
        if handler is None:
            return _error(rid, -32601, f"unknown method {msg['method']!r}")
        if not isinstance(params, dict):
            return _error(rid, -32602, "params must be an object")
        try:
            result = await asyncio.to_thread(handler, params)
            if isinstance(result, Awaitable):
                result = await result
        except RpcError as exc:
            return _error(rid, exc.code, str(exc))
        except (KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
            return _error(rid, -32000, str(exc))
        return {"jsonrpc": "2.0", "id": rid, "result": result if result is not None else {}}


def _error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


async def _send(client: ServerConnection, message: str) -> None:
    with contextlib.suppress(ConnectionClosed):
        await client.send(message)
