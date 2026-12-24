"""A connected service's sign-in ends while SPA uses it (ADR-0078 §6): the call says which
service in a typed error, is sent at most once, and the task ends with its work saved."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest
from mcp.shared.auth import OAuthToken
from spa_core.app import Application
from spa_core.config import McpServerSettings
from spa_core.integrations import mcp_oauth
from spa_core.integrations.mcp import McpManager, McpPollingContract
from spa_core.integrations.win32_system import PowerStatus
from spa_core.storage.secrets import SecretStore
from spa_core.storage.watches import canonical_hash
from spa_core.tools.base import SignInEnded
from spa_model import ModelResponse, ToolCall

from .test_mcp_own_app import SERVER_ID, Connected
from .vendor_server import Vendor, browse

NOW = datetime(2026, 12, 12, 12, tzinfo=UTC)
KEY = "Bearer sample-key"


@pytest.fixture(scope="module")
def _vendor() -> Iterator[Vendor]:
    made = Vendor()
    made.start()
    yield made
    made.stop()


@pytest.fixture
def vendor(_vendor: Vendor) -> Vendor:
    _vendor.reset()
    return _vendor


def _status(manager: McpManager, name: str, wanted: str) -> str:
    """The server's state once it is ``wanted``; the connection closes on its own thread."""
    for _ in range(200):
        if manager.status.get(name, {}).get("state") == wanted:
            break
        time.sleep(0.02)
    return str(manager.status.get(name, {}).get("state"))


# ---- the typed error ---------------------------------------------------------------------
@pytest.mark.parametrize("auth", ["oauth", "own_app", "service"])
def test_a_sign_in_that_cannot_be_renewed_names_the_server(vendor: Vendor, auth: str) -> None:
    vendor.registers = True  # one-click sign-in registers itself
    made = Connected(vendor, auth)
    events: list[tuple[str, dict[str, Any]]] = []
    made.manager = McpManager(lambda method, params: events.append((method, params)), made.store)
    try:
        made.sign_in()
        tool = made.start()
        vendor.on_call, vendor.reject_token = "401", True
        with pytest.raises(SignInEnded) as ended:
            tool.run({})
        error = ended.value
        assert (error.server_id, error.name, error.key) == (SERVER_ID, "vendor", False)
        assert vendor.calls == 1
        assert _status(made.manager, "vendor", "sign_in") == "sign_in"
        said = [p for m, p in events if m == "mcp.error"]
        assert [e["sign_in"] for e in said] == [SERVER_ID]
    finally:
        made.manager.stop()


def test_a_sign_in_that_ended_before_the_call_sends_nothing(vendor: Vendor) -> None:
    made = Connected(vendor)
    try:
        made.sign_in()
        tool = made.start()
        vendor.reject_token = True
        made.end_soon()
        with pytest.raises(SignInEnded):
            tool.run({})
        assert vendor.calls == 0
    finally:
        made.manager.stop()


@pytest.mark.parametrize("auth", ["oauth", "own_app", "service"])
def test_an_ended_sign_in_stays_ended_after_connecting_again(vendor: Vendor, auth: str) -> None:
    """The server may still list its tools for the old token, after a restart too."""
    vendor.registers = True
    made = Connected(vendor, auth)
    try:
        made.sign_in()
        tool = made.start()
        vendor.on_call, vendor.reject_token = "401", True
        with pytest.raises(SignInEnded):
            tool.run({})
        assert _status(made.manager, "vendor", "sign_in") == "sign_in"

        made.manager.stop()
        made.manager.start([made.server])

        for _ in range(100):  # nothing may turn it into "connected" later
            assert made.manager.status.get("vendor", {}).get("state") != "connected"
            time.sleep(0.01)
        assert _status(made.manager, "vendor", "sign_in") == "sign_in"

        vendor.on_call, vendor.reject_token = "", False
        # Only a new sign-in clears it. One-click sign-in starts from an empty store in SPA.
        if auth == "oauth":
            made.manager.token_storage(made.server).sign_out()
        made.sign_in()
        made.manager.start([made.server])
        assert _status(made.manager, "vendor", "connected") == "connected"
    finally:
        made.manager.stop()


def test_a_late_refusal_does_not_end_a_newer_sign_in() -> None:
    store = SecretStore()
    storage = mcp_oauth.SecretTokenStorage(store, "s-one")
    anyio.run(storage.set_tokens, OAuthToken(access_token="first"))  # noqa: S106
    old = storage.saved()
    anyio.run(storage.set_tokens, OAuthToken(access_token="second"))  # noqa: S106

    storage.note_ended(old)
    assert not storage.ended()

    storage.note_ended(storage.saved())
    assert storage.ended()


def _keyed(vendor: Vendor) -> tuple[McpManager, McpServerSettings]:
    """A server that takes a key in a header and has no sign-in."""
    vendor.tokens.add(KEY.removeprefix("Bearer "))
    server = McpServerSettings(
        id="s-keyed", name="keyed", url=vendor.url, header_keys=["Authorization"]
    )
    store = SecretStore()
    store.set("mcp/s-keyed/header/Authorization", KEY)
    return McpManager(lambda method, params: None, store), server


def test_a_refused_key_names_the_server_too(vendor: Vendor) -> None:
    manager, server = _keyed(vendor)
    try:
        manager.start([server])
        [tool] = manager.tools
        vendor.on_call = "401"
        with pytest.raises(SignInEnded) as ended:
            tool.run({})
        assert (ended.value.server_id, ended.value.key) == ("s-keyed", True)
        assert vendor.calls == 1 and "sample-key" not in str(ended.value)
    finally:
        manager.stop()


@pytest.mark.parametrize(("keys", "refused"), [(["X-Api-Key"], True), ([], False)])
def test_without_a_sign_in_only_a_server_with_a_key_keeps_a_refused_call(
    keys: list[str], refused: bool
) -> None:
    server = McpServerSettings(name="plain", url="https://example.org/mcp", header_keys=keys)

    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401)

    async def call() -> mcp_oauth.ConnectionAuth:
        auth = mcp_oauth.connect_auth(server.url, None, server)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer), auth=auth) as http:
            await http.post(server.url, json={"method": "tools/call"})
        return auth

    assert (anyio.run(call).refused is not None) is refused


# ---- a whole task ------------------------------------------------------------------------
def _agent(harness: Any, made: Connected, replies: list[ModelResponse]) -> Any:
    h = harness(replies, extra=[made.start()])
    h.settings.mcp_servers = [made.server]
    emit = h.agent._emit

    def answer(method: str, params: dict[str, Any]) -> None:
        emit(method, params)
        if method == "approval.requested":
            h.agent.respond(params["approval_id"], "approve")

    h.agent._emit = answer
    return h


def _send(call_id: str) -> ModelResponse:
    return ModelResponse(tool_calls=(ToolCall("vendor__send", {"text": "hi"}, id=call_id),))


def test_a_renewed_sign_in_lets_the_task_go_on_and_sends_each_call_once(
    vendor: Vendor, harness: Any
) -> None:
    made = Connected(vendor)
    try:
        made.sign_in()
        vendor.on_call = "401"
        h = _agent(harness, made, [_send("a"), _send("b"), ModelResponse(text="Sent.")])
        emit = h.agent._emit

        def only_the_first_is_refused(method: str, params: dict[str, Any]) -> None:
            if method == "tool.failed":
                vendor.on_call = ""
            emit(method, params)

        h.agent._emit = only_the_first_is_refused
        h.agent.submit("Send the greeting")
        done = h.wait_for("task.completed", 15)
        assert done["end"]["kind"] == "done"
        assert (vendor.calls, vendor.done) == (2, 1)
        assert [r["grant_type"] for r in vendor.token_requests][-1] == "refresh_token"
    finally:
        made.manager.stop()


def test_a_task_ends_when_the_sign_in_cannot_be_renewed(vendor: Vendor, harness: Any) -> None:
    made = Connected(vendor)
    try:
        made.sign_in()
        vendor.on_call, vendor.reject_token = "401", True
        h = _agent(harness, made, [_send("a"), ModelResponse(text="never asked for")])
        h.agent.submit("Send the greeting")
        failed = h.wait_for("task.failed", 15)
        assert failed["end"] == {
            "kind": "auth_expired",
            "why": "The sign-in to vendor has ended.",
            "reconnect": {"server_id": SERVER_ID, "name": "vendor"},
        }
        assert "task.completed" not in h.methods() and vendor.calls == 1
    finally:
        made.manager.stop()


# ---- a watch -----------------------------------------------------------------------------
@pytest.fixture
def watching(
    vendor: Vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Application]:
    vendor.registers = True
    data = tmp_path / "app-data"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    # The application keeps sign-ins only on Windows; here they stay in memory, on any system.
    monkeypatch.setattr(Application, "_open_secrets", lambda self, folder: SecretStore())
    app = Application(data)
    app.settings.proactivity_level = "suggest"
    app.settings.quiet_hours_enabled = False
    app.settings.mcp_servers = [
        McpServerSettings(id=SERVER_ID, name="vendor", url=vendor.url, auth="oauth")
    ]
    monkeypatch.setattr(app.watches, "_power", PowerStatus)
    monkeypatch.setattr(app.watches, "_focus_busy", lambda: "")
    monkeypatch.setattr(app, "_start_mcp", lambda: None)
    try:
        app.mcp.sign_in(app.settings.mcp_servers[0], browse, timeout=10)
        app.mcp.start(app.settings.mcp_servers)
        yield app
    finally:
        app.mcp.stop()
        app.watches.stop()
        app.watch_store.close()
        app.memory.close()


def _watch(app: Application) -> dict[str, Any]:
    """A watch that may read the service's feed, approved as the user would."""
    [tool] = app.mcp.tools
    contract = McpPollingContract(
        tool.server_identity,
        tool.remote_name,
        canonical_hash(tool.spec.input_schema),
        "Sample account",
    )
    app.mcp._polling_contracts[(tool.server_identity, tool.remote_name)] = contract
    app.mcp.start(app.settings.mcp_servers)
    [tool] = app.mcp.tools
    return app.server._handlers["watches.create"](
        {
            "kind": "mcp",
            "target": {"tool": tool.permission_key, "arguments": {"text": "news"}},
            "grant_mcp_read": True,
        }
    )["watch"]


def _runs(app: Application, count: int, start: int = 1) -> None:
    for hour in range(start, start + count):
        app.watches.tick(NOW + timedelta(hours=hour))


def _end(vendor: Vendor) -> None:
    """Calls and the token are refused and can't be renewed."""
    vendor.tokens.clear()
    vendor.reject_token = True


def _meeting(app: Application, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """The watches that came to say the service needs the user."""
    met: set[str] = set()
    say = app.watches._say_sign_in

    def noted(watch: dict[str, Any], *args: Any) -> None:
        met.add(watch["id"])
        say(watch, *args)

    monkeypatch.setattr(app.watches, "_say_sign_in", noted)
    return met


def _changes(app: Application) -> list[dict[str, Any]]:
    return [
        item
        for item in app.watches.inbox()["items"]
        if item.get("evidence", {}).get("outcome") != "sign_in"
    ]


def _sign_in_notices(app: Application) -> list[dict[str, Any]]:
    return [
        item
        for item in app.watches.inbox()["items"]
        if item.get("evidence", {}).get("outcome") == "sign_in"
    ]


def test_watches_that_meet_an_ended_sign_in_leave_one_notice(
    vendor: Vendor, watching: Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = watching
    first = _watch(app)
    second = _watch(app)
    app.watches.tick(NOW)  # the baseline
    assert _sign_in_notices(app) == []
    met = _meeting(app, monkeypatch)
    _end(vendor)

    _runs(app, 1)
    # The connection closes on its own thread, with no tool call: the watch's read did it.
    assert _status(app.mcp, "vendor", "sign_in") == "sign_in"
    _runs(app, 2, start=2)

    assert met == {first["id"], second["id"]}
    [notice] = _sign_in_notices(app)
    assert notice["title"] == "vendor needs you to sign in again"
    assert notice["evidence"]["reconnect"] == {"server_id": SERVER_ID, "name": "vendor"}
    assert first["name"] in notice["summary"] or second["name"] in notice["summary"]
    assert "sample" not in json.dumps(notice)
    assert app.watch_store.list_read_grants(), "the watches keep their reviewed access"
    audit = [e for e in app.audit.tail() if e["kind"] == "watch_tick_failed"]
    assert audit == [], "the run ends on its own, not in the worker's catch-all"


def test_a_sign_in_that_a_call_is_refused_for_signs_the_service_out(
    vendor: Vendor, watching: Application
) -> None:
    """The server still lists its tools, so nothing else ends the connection."""
    app = watching
    _watch(app)
    app.watches.tick(NOW)
    vendor.on_call, vendor.reject_token = "401", True

    _runs(app, 1)

    assert _status(app.mcp, "vendor", "sign_in") == "sign_in"


def test_a_sign_in_that_ends_again_is_told_again(
    vendor: Vendor, watching: Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = watching
    monkeypatch.setattr(app.mcp_service, "_open_browser", browse)
    _watch(app)
    app.watches.tick(NOW)
    _end(vendor)
    _runs(app, 1)
    assert _status(app.mcp, "vendor", "sign_in") == "sign_in"
    assert len(_sign_in_notices(app)) == 1

    vendor.reject_token = False
    app.mcp_sign_in(SERVER_ID)  # as the button does
    storage = app.mcp.token_storage(app.settings.mcp_servers[0])
    for _ in range(500):
        if not app.mcp_service._active_connects and not storage.ended():
            break
        time.sleep(0.02)
    assert not storage.ended()
    app.mcp.start(app.settings.mcp_servers)
    _watch(app)  # a new sign-in ends what was allowed before, so the watch is approved anew
    app.watches.tick(NOW + timedelta(hours=10))
    _end(vendor)
    _runs(app, 2, start=11)

    assert len(_sign_in_notices(app)) == 2


def test_a_watch_whose_service_was_already_signed_out_says_so_once(
    vendor: Vendor, watching: Application
) -> None:
    """The connection was closed first (by a task, or at start): the watch finds no tool."""
    app = watching
    _watch(app)
    app.watches.tick(NOW)
    vendor.tokens.clear()
    vendor.reject_token = True
    app.mcp.stop()
    app.mcp.start(app.settings.mcp_servers)
    assert _status(app.mcp, "vendor", "sign_in") == "sign_in"

    _runs(app, 3)

    assert len(_sign_in_notices(app)) == 1


def _keyed_watch(app: Application, vendor: Vendor) -> dict[str, Any]:
    """A watch on a server that takes a key in place of the signed-in one."""
    app.mcp.stop()
    vendor.tokens.add(KEY.removeprefix("Bearer "))
    server = McpServerSettings(
        id="s-keyed", name="keyed", url=vendor.url, header_keys=["Authorization"]
    )
    app.secrets.set("mcp/s-keyed/header/Authorization", KEY)
    app.settings.mcp_servers = [server]
    app.mcp.start(app.settings.mcp_servers)
    return _watch(app)


def test_a_watch_of_a_refused_key_says_to_check_it(vendor: Vendor, watching: Application) -> None:
    app = watching
    _keyed_watch(app, vendor)
    app.watches.tick(NOW)
    vendor.on_call = "401"

    _runs(app, 3)

    [notice] = _sign_in_notices(app)
    assert notice["title"] == "keyed did not accept its key"
    assert notice["evidence"]["key"] is True
    assert "sample" not in json.dumps(notice)


def test_a_notice_about_the_key_is_not_a_change_the_watch_saw(
    vendor: Vendor, watching: Application
) -> None:
    app = watching
    watch = _keyed_watch(app, vendor)
    app.watches.tick(NOW)
    vendor.news = ["A sample entry"]
    _runs(app, 1)
    [change] = _changes(app)
    told = (app.watch_store.get_state(watch["id"]) or {})["last_fingerprint"]

    vendor.on_call = "401"
    _runs(app, 1, start=2)
    assert len(_sign_in_notices(app)) == 1
    assert (app.watch_store.get_state(watch["id"]) or {})["last_fingerprint"] == told

    vendor.on_call = ""  # the key works again
    _runs(app, 2, start=3)
    assert _changes(app) == [change], "the change is not told again"


def test_a_service_that_only_cannot_be_reached_leaves_no_sign_in_notice(
    vendor: Vendor, watching: Application
) -> None:
    app = watching
    _watch(app)
    app.watches.tick(NOW)
    vendor.down = True
    app.mcp.stop()
    app.mcp.start(app.settings.mcp_servers)
    assert _status(app.mcp, "vendor", "error") == "error"

    _runs(app, 3)

    assert _sign_in_notices(app) == []
