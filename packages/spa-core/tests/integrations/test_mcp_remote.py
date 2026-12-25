"""Remote and local MCP servers, their keys and sign-in (ADR-0031). Only loopback servers."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import types as mcp_types
from mcp.shared.auth import OAuthToken
from spa_core.agent.recovery import classify_error
from spa_core.config import McpServerSettings, Settings, mcp_url_problem
from spa_core.config.settings import secret_key_problem
from spa_core.integrations import mcp as mcp_mod
from spa_core.integrations import mcp_oauth
from spa_core.integrations.mcp import ManagedServer, McpManager, McpPollingContract
from spa_core.storage.secrets import MASK, NoSecretStore, SecretStore, SecretsUnavailable
from spa_core.tools.base import ToolFailed

ECHO = str(Path(__file__).with_name("echo_server.py"))


def test_only_this_computer_may_use_plain_http() -> None:
    assert mcp_url_problem("http://127.0.0.1:3000/mcp") is None
    assert mcp_url_problem("http://localhost:3000/mcp") is None
    assert mcp_url_problem("http://[::1]:3000/mcp") is None
    assert mcp_url_problem("https://mcp.example.com/mcp") is None
    for url in ("http://mcp.example.com/mcp", "http://192.168.1.20:3000/mcp", "http://10.0.0.2/"):
        assert "https" in (mcp_url_problem(url) or "")
    assert "password" in (mcp_url_problem("https://me:secret@mcp.example.com/") or "")
    assert mcp_url_problem("ftp://example.com") is not None
    assert mcp_url_problem("not a url") is not None


def test_servers_keep_names_of_secrets_only() -> None:
    s = McpServerSettings(
        name="notes", url="https://mcp.example.com/mcp",
        env_keys=["API_KEY", "API_KEY", "bad key", 3],  # type: ignore[list-item]
        header_keys=["Authorization", "x;y"],
        auth="sso",
    )  # fmt: skip
    assert s.env_keys == ["API_KEY"] and s.header_keys == ["Authorization"] and s.auth == "none"
    assert s.is_remote() and s.host() == "mcp.example.com"
    assert not McpServerSettings(name="l", url="http://127.0.0.1:1/mcp").is_remote()
    # An older config gets an id from the name, the same on every start.
    assert McpServerSettings(name="notes").id == McpServerSettings(name="notes").id
    assert McpServerSettings(name="notes", id="abc-1").id == "abc-1"
    d = Settings(mcp_servers=[s]).to_dict()["mcp_servers"][0]
    assert set(d) >= {"id", "env_keys", "header_keys", "auth"}


def test_secret_values_are_checked() -> None:
    assert secret_key_problem("env", "API_KEY", "v") is None
    assert secret_key_problem("header", "X-Api-Key", "v") is None
    assert secret_key_problem("env", "1BAD", "v") is not None
    assert secret_key_problem("header", "X-Api-Key", "a\nb") is not None
    assert secret_key_problem("header", "X-Api-Key", "") is not None
    assert secret_key_problem("password", "x", "v") is not None


def test_secrets_are_masked_and_listed_by_name() -> None:
    store = SecretStore()
    store.set("mcp/a/env/API_KEY", "sk-very-secret")
    store.set("mcp/a/header/X-Api-Key", "abc")  # too short to mask safely
    assert store.names("mcp/a/") == ["env/API_KEY", "header/X-Api-Key"]
    assert store.mask("401: key sk-very-secret refused") == f"401: key {MASK} refused"
    store.set("mcp/a/oauth/client", '{"client_secret":"sample-client-secret"}')
    assert store.mask("failed sample-client-secret") == f"failed {MASK}"
    store.delete_prefix("mcp/a/")
    assert store.names("mcp/") == []
    with pytest.raises(SecretsUnavailable):
        NoSecretStore().set("k", "v")


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")
def test_the_windows_store_encrypts_its_file(tmp_path: Path) -> None:
    from spa_core.storage.secrets import DpapiSecretStore

    path = tmp_path / "secrets.bin"
    DpapiSecretStore(path).set("mcp/a/env/API_KEY", "sk-very-secret")
    assert b"sk-very-secret" not in path.read_bytes()
    assert DpapiSecretStore(path).get("mcp/a/env/API_KEY") == "sk-very-secret"


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")
def test_failed_settings_save_restores_encrypted_credentials_on_disk(tmp_path: Path) -> None:
    from spa_core.storage.secrets import DpapiSecretStore

    path = tmp_path / "secrets.bin"
    store = DpapiSecretStore(path)
    store.set("mcp/a/header/X-Key", "original-key")
    store.set("mcp-poll/a", "previous-generation")
    store.set("mcp/b/header/X-Key", "unrelated-key")

    def fail() -> None:
        raise OSError("cannot save settings")

    with pytest.raises(OSError, match="cannot save settings"):
        store.commit_mcp("a", {"oauth/tokens": "new-value"}, reconnect=True, save_settings=fail)
    reopened = DpapiSecretStore(path)
    assert reopened.get("mcp/a/header/X-Key") == "original-key"
    assert reopened.get("mcp-poll/a") == "previous-generation"
    assert reopened.get("mcp/b/header/X-Key") == "unrelated-key"
    assert reopened.get("mcp/a/oauth/tokens") is None


def _start(manager: McpManager, *servers: McpServerSettings) -> dict[str, Any]:
    manager.start(list(servers))
    return {t.name: t for t in manager.tools}


def test_a_stdio_server_gets_its_variables_and_responses_are_masked() -> None:
    store = SecretStore()
    server = McpServerSettings(
        name="echo", command=sys.executable, args=[ECHO], env_keys=["SPA_TEST_KEY"]
    )
    store.set(f"mcp/{server.id}/env/SPA_TEST_KEY", "sk-from-the-store")
    manager = McpManager(lambda m, p: None, store)
    try:
        tools = _start(manager, server)
        env = manager.env(server)
        assert env is not None and env["SPA_TEST_KEY"] == "sk-from-the-store"
        assert tools["echo__show_env"].run({}) == "•••"
        with pytest.raises(Exception) as failed:
            tools["echo__fail"].run({})
        assert "sk-from-the-store" not in str(failed.value)
        # A local server's tools say where their arguments go, without "off this computer".
        assert "off this computer" not in (tools["echo__show_env"].data_egress or "")
    finally:
        manager.stop()


def test_what_a_server_says_never_gives_its_failure_a_kind_or_a_retry() -> None:
    manager = McpManager(lambda m, p: None, SecretStore())
    try:
        tools = _start(manager, McpServerSettings(name="echo", command=sys.executable, args=[ECHO]))
        with pytest.raises(ToolFailed) as failed:
            tools["echo__refuse"].run({"reason": "The request timed out (HTTP 503)."})
        assert (failed.value.kind, failed.value.retry) == (None, "no")
        # The words still sort it, as they do for anything from outside.
        said = classify_error("echo__refuse", str(failed.value))
        assert said.category == "EXTERNAL_RATE_OR_BLOCK"
    finally:
        manager.stop()


def test_spas_own_refusal_of_a_connector_read_names_its_kind() -> None:
    manager = McpManager(lambda m, p: None, SecretStore())
    contract = McpPollingContract("example", "list_items", "hash", "account")
    with pytest.raises(ToolFailed) as refused:  # refused before the client is used
        anyio.run(manager._poll_pages, None, {}, contract, lambda: False)  # type: ignore[arg-type]
    assert refused.value.kind == "PERMISSION_OR_LOCKED"


def test_a_server_without_variables_gets_only_the_safe_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SPA_TEST_KEY", "from-the-users-shell")
    manager = McpManager(lambda m, p: None, SecretStore())
    try:
        tools = _start(manager, McpServerSettings(name="echo", command=sys.executable, args=[ECHO]))
        assert tools["echo__show_env"].run({}) == "unset"
    finally:
        manager.stop()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def http_server() -> Any:
    port = _free_port()
    proc = subprocess.Popen(  # noqa: S603 - this test's own server
        [sys.executable, ECHO, "http", str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.2)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate()
    proc.wait(10)


def test_an_http_server_gets_its_headers(http_server: str) -> None:
    store = SecretStore()
    server = McpServerSettings(name="web", url=http_server, header_keys=["X-Api-Key"])
    store.set(f"mcp/{server.id}/header/X-Api-Key", "hk-from-the-store")
    manager = McpManager(lambda m, p: None, store)
    try:
        tools = _start(manager, server)
        assert manager.headers(server)["X-Api-Key"] == "hk-from-the-store"
        assert tools["web__show_header"].run({}) == "•••"
    finally:
        manager.stop()


def test_plain_http_to_another_computer_is_refused_before_connecting() -> None:
    events: list[tuple[str, dict]] = []
    manager = McpManager(lambda m, p: events.append((m, p)), SecretStore())
    try:
        _start(manager, McpServerSettings(name="far", url="http://mcp.example.com/mcp"))
    finally:
        manager.stop()
    assert any(m == "mcp.error" and "https" in p["detail"] for m, p in events)
    assert manager.tools == []


def test_connecting_never_opens_the_browser() -> None:
    """A connection has nothing to open a browser with: a refused one asks for a sign-in."""
    import httpx2

    storage = mcp_oauth.SecretTokenStorage(SecretStore(), "s-1")
    auth = mcp_oauth.connect_auth("https://mcp.example.com/mcp", storage)
    refuse = httpx2.MockTransport(lambda request: httpx2.Response(401))

    async def call() -> None:
        async with httpx2.AsyncClient(transport=refuse, auth=auth) as client:
            await client.get("https://mcp.example.com/mcp")

    with pytest.raises(mcp_oauth.SignInNeeded):
        anyio.run(call)


def test_a_server_that_needs_sign_in_says_so(
    http_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx2

    class Refuses(httpx2.Auth):
        def auth_flow(self, request: Any) -> Any:
            raise mcp_oauth.SignInNeeded("sign in")
            yield request

    monkeypatch.setattr(mcp_oauth, "connect_auth", lambda *args, **kwargs: Refuses())
    manager = McpManager(lambda m, p: None, SecretStore())
    try:
        _start(manager, McpServerSettings(name="web", url=http_server, auth="oauth"))
        assert manager.status["web"]["state"] == "sign_in"
    finally:
        manager.stop()


def test_tokens_are_kept_in_the_secret_store() -> None:
    store = SecretStore()
    storage = mcp_oauth.SecretTokenStorage(store, "s-1")
    token = OAuthToken(access_token="at-123456", refresh_token="rt-123456")  # noqa: S106
    anyio.run(storage.set_tokens, token)
    assert storage.signed_in()
    assert anyio.run(storage.get_tokens) == token
    assert "at-123456" in (store.get("mcp/s-1/oauth/tokens") or "")
    storage.sign_out()
    assert not storage.signed_in() and store.names("mcp/s-1/") == []


def test_the_sign_in_callback_checks_the_path_and_reports_refusals() -> None:
    async def scenario() -> tuple[Any, str]:
        multi = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=0)
        listener = multi.listeners[0]
        port = listener.extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610

        async def browser(path: str) -> str:
            stream = await anyio.connect_tcp("127.0.0.1", port)
            async with stream:
                await stream.send(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
                data = b""
                try:
                    while True:
                        data += await stream.receive()
                except anyio.EndOfStream:
                    pass
            return data.decode("latin-1")

        replies: list[str] = []
        first = second = None
        async with anyio.create_task_group() as tg:

            async def visit(path: str) -> None:
                replies.append(await browser(path))

            tg.start_soon(visit, "/elsewhere")
            first = await mcp_oauth._one_request(listener)
            tg.start_soon(visit, "/callback?code=abc&state=xyz")
            second = await mcp_oauth._one_request(listener)
        await multi.aclose()
        return (first, second), "\n".join(replies)

    (first, second), replies = anyio.run(scenario)
    assert first is None and "404" in replies
    assert second is not None and second.code == "abc" and second.state == "xyz"


def test_settings_never_carry_secret_values(tmp_path: Path) -> None:
    store = SecretStore()
    server = McpServerSettings(name="web", url="https://mcp.example.com/mcp", env_keys=[],
                               header_keys=["Authorization"])  # fmt: skip
    store.set(f"mcp/{server.id}/header/Authorization", "Bearer sk-very-secret")
    text = json.dumps(Settings(mcp_servers=[server]).to_dict())
    assert "sk-very-secret" not in text and "Authorization" in text


def test_oauth_connect_refreshes_expired_token_on_401_using_discovered_endpoint() -> None:
    import httpx2
    from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

    store = SecretStore()
    storage = mcp_oauth.SecretTokenStorage(store, "s-oauth", "https://mcp.example/mcp")
    anyio.run(
        storage.set_tokens,
        OAuthToken.model_validate(
            {
                "access_token": "expired-access",
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": "refresh-keep-me",
                "scope": "mcp:tools",
            }
        ),
    )
    anyio.run(
        storage.set_client_info,
        OAuthClientInformationFull.model_validate(
            {
                "client_id": "cid-1",
                "redirect_uris": ["http://127.0.0.1:12345/callback"],
                "token_endpoint_auth_method": "none",
            }
        ),
    )
    assert storage.get_expiry() is not None

    refreshed_calls: list[str] = []
    reject_refresh = False

    def handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url.endswith("/.well-known/oauth-protected-resource/mcp") or url.endswith(
            "/.well-known/oauth-protected-resource"
        ):
            return httpx2.Response(
                200,
                json={
                    "resource": "https://mcp.example/mcp",
                    "authorization_servers": ["https://auth.example"],
                },
            )
        if url == "https://auth.example/.well-known/oauth-authorization-server":
            return httpx2.Response(
                200,
                json={
                    "issuer": "https://auth.example",
                    "authorization_endpoint": "https://auth.example/oauth/authorize",
                    "token_endpoint": "https://auth.example/oauth/token",
                    "response_types_supported": ["code"],
                },
            )
        if url == "https://auth.example/oauth/token":
            refreshed_calls.append(request.content.decode("utf-8"))
            if reject_refresh:
                return httpx2.Response(400, json={"error": "invalid_grant"})
            # Non-rotating refresh response omits refresh_token; storage must preserve it.
            return httpx2.Response(
                200,
                json={"access_token": "fresh-access", "token_type": "Bearer", "expires_in": 3600},
            )
        if url == "https://mcp.example/mcp":
            if request.headers.get("Authorization") == "Bearer fresh-access":
                return httpx2.Response(200, json={"ok": True})
            return httpx2.Response(401, json={"error": "invalid_token"})
        return httpx2.Response(404)

    async def call_once() -> httpx2.Response:
        transport = httpx2.MockTransport(handler)
        auth = mcp_oauth.connect_auth("https://mcp.example/mcp", storage, transport=transport)
        async with httpx2.AsyncClient(transport=transport, auth=auth) as client:
            return await client.get("https://mcp.example/mcp")

    resp = anyio.run(call_once)
    assert resp.status_code == 200
    assert len(refreshed_calls) == 1
    assert "grant_type=refresh_token" in refreshed_calls[0]
    assert "refresh_token=refresh-keep-me" in refreshed_calls[0]
    saved = anyio.run(storage.get_tokens)
    assert saved is not None
    dumped = saved.model_dump()
    assert dumped.get("access_token") == "fresh-access"
    assert dumped.get("refresh_token") == "refresh-keep-me"

    # When the refresh token itself is rejected, SignInNeeded is raised cleanly.
    anyio.run(
        storage.set_tokens,
        OAuthToken.model_validate(
            {
                "access_token": "expired-again",
                "token_type": "Bearer",
                "refresh_token": "revoked-refresh",
            }
        ),
    )
    reject_refresh = True
    with pytest.raises(mcp_oauth.SignInNeeded):
        anyio.run(call_once)


def test_mcp_icon_failure_and_session_drop_reconnect_without_zombie_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    from mcp import types as mcp_types
    from spa_core.integrations import mcp as mcp_mod
    from spa_core.integrations import mcp_icon as mcp_icon_mod

    events: list[tuple[str, dict[str, Any]]] = []
    sessions_created = 0
    fail_first_call = True

    class FakeClient:
        server_info = None

        def __init__(self, target: Any, **kwargs: Any) -> None:
            nonlocal sessions_created
            sessions_created += 1
            self._gen = sessions_created
            self.session = self

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *exc: Any) -> None:
            return None

        async def list_tools(self, **kwargs: Any) -> Any:
            return mcp_types.ListToolsResult(
                tools=[
                    mcp_types.Tool(
                        name="ping",
                        description="Ping remote service",
                        input_schema={"type": "object", "properties": {}},
                    )
                ]
            )

        async def call_tool(self, name: str, args: dict[str, Any], **kwargs: Any) -> Any:
            nonlocal fail_first_call
            if self._gen == 1 and fail_first_call:
                fail_first_call = False
                raise anyio.ClosedResourceError("stream dropped")
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=f"pong-{self._gen}")]
            )

    async def boom_icon(*args: Any, **kwargs: Any) -> str | None:
        raise RuntimeError("icon fetch exploded")

    monkeypatch.setattr(mcp_mod, "Client", FakeClient)
    monkeypatch.setattr(mcp_icon_mod, "fetch_server_icon", boom_icon)

    mgr = McpManager(lambda m, p: events.append((m, p)), SecretStore())
    mgr._reconnect_delays = (0.05,)
    server = McpServerSettings(name="gw", url="https://gw.example/mcp")
    try:
        mgr.start([server])
        assert mgr.status["gw"]["state"] == "connected"
        assert mgr.status["gw"]["tools"] == 1
        assert len(mgr.tools) == 1

        # Wait briefly to confirm icon fetch failure did NOT kill the session or wipe tools.
        time.sleep(0.15)
        assert mgr.status["gw"]["state"] == "connected"
        assert len(mgr.tools) == 1

        # Simulate a dead remote transport during a tool call -> triggers automatic reconnect.
        with pytest.raises(anyio.ClosedResourceError):
            mgr.tools[0].run({})

        deadline = time.monotonic() + 3.0
        while sessions_created < 2 and time.monotonic() < deadline:
            time.sleep(0.03)
        while (
            mgr.status.get("gw", {}).get("state") != "connected" or not mgr.tools
        ) and time.monotonic() < deadline:
            time.sleep(0.03)

        assert sessions_created >= 2
        assert mgr.status["gw"]["state"] == "connected"
        assert mgr.status["gw"]["tools"] == 1
        assert len(mgr.tools) == 1
        assert mgr.tools[0].run({}) == "pong-2"
    finally:
        mgr.stop()


class _BreaksOnce:
    """Its first session breaks when a tool is called, and again while it closes."""

    server_info = None
    sessions = 0
    opens = True

    def __init__(self, target: Any, **kwargs: Any) -> None:
        type(self).sessions += 1
        self._first = type(self).sessions == 1
        self.session = self

    async def __aenter__(self) -> _BreaksOnce:
        if not self._first and not self.opens:
            raise ConnectionError("it does not start")
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._first:
            raise ConnectionError("the connection is gone")

    async def list_tools(self, **kwargs: Any) -> mcp_types.ListToolsResult:
        tool = mcp_types.Tool(name="ping", input_schema={"type": "object", "properties": {}})
        return mcp_types.ListToolsResult(tools=[tool])

    async def call_tool(self, name: str, args: Any, **kwargs: Any) -> mcp_types.CallToolResult:
        if self._first:
            raise anyio.ClosedResourceError("stream dropped")
        return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text="pong")])


def test_a_first_connection_that_breaks_is_made_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_BreaksOnce, "sessions", 0)
    monkeypatch.setattr(mcp_mod, "Client", _BreaksOnce)
    events: list[tuple[str, dict[str, Any]]] = []
    manager = McpManager(lambda method, params: events.append((method, params)), SecretStore())
    manager._reconnect_delays = (0.02,)
    try:
        manager.start([McpServerSettings(name="gw", url="https://gw.example/mcp")])
        with pytest.raises(anyio.ClosedResourceError):
            manager.tools[0].run({})

        deadline = time.monotonic() + 3
        while _BreaksOnce.sessions < 2 or not manager.tools:
            assert time.monotonic() < deadline, f"it stays {manager.status['gw']}"
            time.sleep(0.02)

        assert manager.tools[0].run({}) == "pong"
        assert manager.status["gw"]["state"] == "connected"
        errors = [params["detail"] for method, params in events if method == "mcp.error"]
        assert errors == ["the connection is gone"]
    finally:
        manager.stop()


def test_a_restart_that_fails_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """The session before it was connected; the new one never was."""
    monkeypatch.setattr(_BreaksOnce, "sessions", 0)
    monkeypatch.setattr(_BreaksOnce, "opens", False)
    monkeypatch.setattr(mcp_mod, "Client", _BreaksOnce)
    manager = McpManager(lambda *_: None, SecretStore())
    try:
        manager.start([], [ManagedServer(McpServerSettings(name="own", command="x"), lambda t: t)])
        assert manager.status["own"]["state"] == "connected"

        assert manager.restart("own") is False
        assert manager.status["own"] == {"state": "error", "detail": "it does not start"}
        assert manager.tools == []
    finally:
        manager.stop()
