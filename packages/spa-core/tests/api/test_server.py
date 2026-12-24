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


@pytest.mark.parametrize("invalid", [False, 0, "", [], None])
def test_invalid_params_never_become_an_empty_command(invalid: object) -> None:
    server = EventServer("secret-token", "s1")
    server.handle("command", lambda p: pytest.fail("invalid command ran"))
    message = {"jsonrpc": "2.0", "id": 1, "method": "command", "params": invalid}
    reply = asyncio.run(server._dispatch(json.dumps(message)))
    assert reply and reply["error"]["code"] == -32602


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


def test_a_handler_that_breaks_still_gets_a_reply_and_the_next_request_too() -> None:
    class Odd(Exception):
        pass

    def broken(p: dict[str, object]) -> object:
        raise Odd("not one of the expected errors")

    server = EventServer("t", "s1")
    server.handle("broken", broken)
    server.handle("state.get", lambda p: {"ok": True})
    server.handle("task.cancel", broken)
    loop, port = _serve(server)

    async def scenario() -> None:
        async with connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(_auth("t"))
            await ws.recv()
            for rid, method in ((2, "broken"), (3, "task.cancel"), (4, "state.get")):
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method}))
            replies = {}
            for _ in range(3):
                reply = json.loads(await asyncio.wait_for(ws.recv(), 3))
                replies[reply["id"]] = reply
            assert replies[2]["error"]["code"] == -32603
            assert replies[3]["error"]["code"] == -32603
            assert replies[4]["result"] == {"ok": True}

    try:
        asyncio.run(scenario())
    finally:
        asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)


def test_stop_is_answered_while_a_slow_request_runs() -> None:
    """A slow request must not hold back Stop: the user presses it because something is wrong."""
    server = EventServer("t", "s1")
    release = threading.Event()
    stopped = threading.Event()
    server.handle("slow.thing", lambda p: release.wait(10) and {"slow": True})
    server.handle("task.cancel", lambda p: stopped.set())
    server.handle("state.get", lambda p: {"ok": True})
    loop, port = _serve(server)

    async def scenario() -> None:
        async with connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(_auth("t"))
            await ws.recv()
            for rid, method in ((2, "slow.thing"), (3, "state.get"), (4, "task.cancel")):
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method}))
            first = json.loads(await asyncio.wait_for(ws.recv(), 3))
            assert first["id"] == 4 and stopped.is_set()  # Stop went first
            release.set()
            rest = [json.loads(await asyncio.wait_for(ws.recv(), 3)) for _ in range(2)]
            assert [r["id"] for r in rest] == [2, 3]  # the others kept their order

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)


def test_looking_up_a_sign_in_server_does_not_hold_back_other_requests() -> None:
    """It waits on a server the user just typed, while an approval may be waiting on the user."""
    server = EventServer("t", "s1")
    release = threading.Event()
    server.handle("mcp.auth_server", lambda p: release.wait(10) and {"issuer": ""})
    server.handle("state.get", lambda p: {"ok": True})
    loop, port = _serve(server)

    async def scenario() -> None:
        async with connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(_auth("t"))
            await ws.recv()
            for rid, method in ((2, "mcp.auth_server"), (3, "state.get")):
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method}))
            assert json.loads(await asyncio.wait_for(ws.recv(), 3))["id"] == 3
            release.set()
            assert json.loads(await asyncio.wait_for(ws.recv(), 3))["id"] == 2

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)


def test_a_digest_does_not_queue_foreground_work_behind_it() -> None:
    server = EventServer("t", "s1")
    started, release = threading.Event(), threading.Event()

    def summarize(params: dict[str, object]) -> dict[str, bool]:
        started.set()
        assert release.wait(5)
        return {"summarized": False}

    server.handle("proactive.summarize", summarize)
    server.handle("instruction.submit", lambda params: {"accepted": True})
    loop, port = _serve(server)

    async def scenario() -> None:
        async with connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(_auth("t"))
            await ws.recv()
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "proactive.summarize"}))
            assert await asyncio.to_thread(started.wait, 3)
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "instruction.submit"}))
            assert json.loads(await asyncio.wait_for(ws.recv(), 3))["id"] == 3
            release.set()
            assert json.loads(await asyncio.wait_for(ws.recv(), 3))["id"] == 2

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
