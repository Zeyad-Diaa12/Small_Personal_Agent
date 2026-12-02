"""The companion connection (ADR-0013)."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from spa_core.api.server import EventServer
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus


def _serve(server: EventServer) -> tuple[asyncio.AbstractEventLoop, int]:
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    port = asyncio.run_coroutine_threadsafe(server.start(), loop).result(5)
    return loop, port


def _auth(token: str) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "auth", "params": {"token": token}})


def test_server_requires_token_and_checks_origin() -> None:
    server = EventServer("secret-token", "s1")
    server.handle("state.get", lambda p: {"ok": True})
    loop, port = _serve(server)
    url = f"ws://127.0.0.1:{port}"

    async def scenario() -> None:
        async with connect(url) as ws:  # wrong token: closed
            await ws.send(_auth("nope"))
            with pytest.raises(ConnectionClosed):
                await ws.recv()
        with pytest.raises(InvalidStatus):  # a web page's origin is refused
            async with connect(url, origin="https://evil.example"):  # type: ignore[arg-type]
                pass
        async with connect(url, origin="http://tauri.localhost") as ws:  # type: ignore[arg-type]
            await ws.send(_auth("secret-token"))
            assert json.loads(await ws.recv())["result"]["schema"] == "spa.events/1"
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "state.get"}))
            assert json.loads(await ws.recv())["result"] == {"ok": True}
            server.emit("agent.thinking", {"step": 1})
            event = json.loads(await ws.recv())
            assert event["method"] == "agent.thinking" and event["params"]["seq"] == 1
            await ws.send("not json")
            with pytest.raises(ConnectionClosed):
                await ws.recv()

    asyncio.run(scenario())
    asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
    loop.call_soon_threadsafe(loop.stop)
