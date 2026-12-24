"""Offline tests for the MCP marketplace, registry validation, and atomic Connect (ADR-0068)."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import anyio
import httpx2
import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import RpcError
from spa_core.config import McpServerSettings, Settings
from spa_core.integrations import mcp_catalog, mcp_oauth
from spa_core.integrations.mcp_catalog import (
    AUTH_MODES,
    BundledCatalog,
    CatalogCategory,
    CatalogEntry,
    load_catalog,
    normalize_mcp_url,
    parse_registry_response,
    search_registry,
    validate_catalog_data,
)
from spa_core.storage.secrets import SecretStore
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeOAuthMcpServer:
    """In-process offline OAuth 2.1 + PKCE + DCR + Streamable-HTTP MCP server on 127.0.0.1."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.allow_dcr = True
        self.auth_methods = ["none"]
        self.authorize_mode = "approve"  # "approve" | "refuse"
        self.valid_api_key = "demo-test-key-0000"
        self.clients: dict[str, dict[str, Any]] = {}
        self.codes: dict[str, dict[str, str]] = {}
        self.tokens: set[str] = set()
        self.registrations = 0
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def oauth_url(self) -> str:
        return f"{self.base}/mcp"

    @property
    def key_url(self) -> str:
        return f"{self.base}/key/mcp"

    @property
    def public_url(self) -> str:
        return f"{self.base}/public/mcp"

    def reset(self) -> None:
        self.allow_dcr = True
        self.auth_methods = ["none"]
        self.authorize_mode = "approve"
        self.clients.clear()
        self.codes.clear()
        self.tokens.clear()
        self.registrations = 0

    def start(self) -> None:
        mcp_oauth_srv = MCPServer("fake-oauth")
        mcp_key_srv = MCPServer("fake-key")
        mcp_pub_srv = MCPServer("fake-pub")

        for srv in (mcp_oauth_srv, mcp_key_srv, mcp_pub_srv):

            @srv.tool()
            def ping() -> str:
                """Return pong."""
                return "pong"

            @srv.tool()
            def echo(text: str = "hello") -> str:
                """Echo back the given text."""
                return f"echo:{text}"

        oauth_asgi = mcp_oauth_srv.streamable_http_app(
            streamable_http_path="/", stateless_http=True
        )
        key_asgi = mcp_key_srv.streamable_http_app(streamable_http_path="/", stateless_http=True)
        pub_asgi = mcp_pub_srv.streamable_http_app(streamable_http_path="/", stateless_http=True)
        owner = self

        async def prm(_request: Request) -> Response:
            return JSONResponse(
                {
                    "resource": owner.oauth_url,
                    "authorization_servers": [owner.base],
                    "bearer_methods_supported": ["header"],
                }
            )

        async def asm(_request: Request) -> Response:
            doc: dict[str, Any] = {
                "issuer": owner.base,
                "authorization_endpoint": f"{owner.base}/authorize",
                "token_endpoint": f"{owner.base}/token",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": owner.auth_methods,
            }
            if owner.allow_dcr:
                doc["registration_endpoint"] = f"{owner.base}/register"
            return JSONResponse(doc)

        async def register(request: Request) -> Response:
            if not owner.allow_dcr:
                return JSONResponse({"error": "registration_not_supported"}, status_code=404)
            body = await request.json()
            owner.registrations += 1
            cid = f"client-{owner.registrations}-{secrets.token_hex(4)}"
            method = body.get("token_endpoint_auth_method", "none")
            if method not in owner.auth_methods:
                return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
            secret = {} if method == "none" else {"client_secret": f"cs-{secrets.token_hex(12)}"}
            owner.clients[cid] = body | secret
            return JSONResponse(
                {
                    **secret,
                    "client_id": cid,
                    "client_name": body.get("client_name", "SPA"),
                    "redirect_uris": body.get("redirect_uris", []),
                    "grant_types": body.get("grant_types", ["authorization_code"]),
                    "response_types": body.get("response_types", ["code"]),
                    "token_endpoint_auth_method": method,
                },
                status_code=201,
            )

        async def authorize(request: Request) -> Response:
            q = request.query_params
            redirect_uri = q.get("redirect_uri", "")
            state = q.get("state", "")
            client_id = q.get("client_id", "")
            code_challenge = q.get("code_challenge", "")
            if owner.authorize_mode == "refuse":
                params = urlencode(
                    {
                        "error": "access_denied",
                        "error_description": "User refused access",
                        "state": state,
                    }
                )
                return RedirectResponse(f"{redirect_uri}?{params}", status_code=302)
            code = f"code-{secrets.token_hex(8)}"
            owner.codes[code] = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
            }
            params = urlencode({"code": code, "state": state})
            return RedirectResponse(f"{redirect_uri}?{params}", status_code=302)

        async def token(request: Request) -> Response:
            form = await request.form()
            code = str(form.get("code") or "")
            verifier = str(form.get("code_verifier") or "")
            grant = owner.codes.pop(code, None)
            if grant is None:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            wanted = owner.clients[grant["client_id"]].get("client_secret")
            basic = request.headers.get("authorization", "").removeprefix("Basic ")
            sent = form.get("client_secret") or base64.b64decode(basic).decode().partition(":")[2]
            if wanted and sent != wanted:
                return JSONResponse({"error": "invalid_client"}, status_code=401)
            digest = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .rstrip(b"=")
                .decode()
            )
            if grant["code_challenge"] and digest != grant["code_challenge"]:
                return JSONResponse(
                    {"error": "invalid_grant", "error_description": "PKCE mismatch"},
                    status_code=400,
                )
            access_token = f"at-secret-{secrets.token_hex(12)}"
            refresh_token = f"rt-secret-{secrets.token_hex(12)}"
            owner.tokens.add(access_token)
            return JSONResponse(
                {
                    "access_token": access_token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "refresh_token": refresh_token,
                }
            )

        @asynccontextmanager
        async def lifespan(_app: Starlette) -> AsyncIterator[None]:
            async with (
                mcp_oauth_srv.session_manager.run(),
                mcp_key_srv.session_manager.run(),
                mcp_pub_srv.session_manager.run(),
            ):
                yield

        app = Starlette(
            routes=[
                Route("/.well-known/oauth-protected-resource/mcp", prm),
                Route("/.well-known/oauth-protected-resource", prm),
                Route("/.well-known/oauth-authorization-server", asm),
                Route("/register", register, methods=["POST"]),
                Route("/authorize", authorize, methods=["GET"]),
                Route("/token", token, methods=["POST"]),
            ],
            lifespan=lifespan,
        )

        class AuthGate:
            def __init__(self, inner: Any) -> None:
                self._inner = inner

            async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
                if scope["type"] != "http":
                    await self._inner(scope, receive, send)
                    return
                path = scope.get("path", "")
                headers = {
                    k.decode("latin-1").lower(): v.decode("latin-1")
                    for k, v in scope.get("headers", [])
                }
                auth = headers.get("authorization", "")

                if path == "/mcp" or path.startswith("/mcp/"):
                    tok = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
                    if tok not in owner.tokens:
                        prm_url = f"{owner.base}/.well-known/oauth-protected-resource/mcp"
                        resp = JSONResponse(
                            {"error": "unauthorized"},
                            status_code=401,
                            headers={"WWW-Authenticate": f'Bearer resource_metadata="{prm_url}"'},
                        )
                        await resp(scope, receive, send)
                        return
                    sub_scope = {**scope, "path": path[4:] or "/"}
                    await oauth_asgi(sub_scope, receive, send)
                    return

                if path == "/key/mcp" or path.startswith("/key/mcp/"):
                    if auth != f"Bearer {owner.valid_api_key}":
                        resp = JSONResponse({"error": "invalid api key"}, status_code=401)
                        await resp(scope, receive, send)
                        return
                    sub_scope = {**scope, "path": path[8:] or "/"}
                    await key_asgi(sub_scope, receive, send)
                    return

                if path == "/public/mcp" or path.startswith("/public/mcp/"):
                    sub_scope = {**scope, "path": path[11:] or "/"}
                    await pub_asgi(sub_scope, receive, send)
                    return

                await self._inner(scope, receive, send)

        config = uvicorn.Config(AuthGate(app), host="127.0.0.1", port=self.port, log_level="error")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.3).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("FakeOAuthMcpServer failed to start")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)


@pytest.fixture(scope="module")
def fake_server() -> Iterator[FakeOAuthMcpServer]:
    srv = FakeOAuthMcpServer()
    srv.start()
    yield srv
    srv.stop()


def _wait_for_event(
    events: list[tuple[str, dict[str, Any]]],
    method: str,
    predicate: Any,
    timeout: float = 15.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for m, p in list(events):
            if m == method and predicate(p):
                return p
        time.sleep(0.03)
    raise AssertionError(f"Timed out waiting for {method}; got {events!r}")


@pytest.fixture
def app_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_server: FakeOAuthMcpServer):
    fake_server.reset()
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    app = Application(tmp_path)
    app.secrets = app.mcp.secrets = SecretStore()
    events: list[tuple[str, dict[str, Any]]] = []
    orig_emit = app.server.emit

    def capture_emit(method: str, params: dict[str, Any]) -> None:
        events.append((method, params))
        orig_emit(method, params)

    app.server.emit = capture_emit  # type: ignore[method-assign]
    app.mcp._on_event = capture_emit
    app.mcp_service._emit = capture_emit
    yield app, events, tmp_path
    app.mcp_service.stop()


def _simulate_browser_visit(auth_url: str) -> None:
    """Follow the OAuth /authorize redirect straight into SPA's loopback /callback."""

    def _visit() -> None:
        with httpx2.Client(timeout=10.0, follow_redirects=True) as client:
            client.get(auth_url)

    threading.Thread(target=_visit, daemon=True).start()


# ---- 1. Catalog validation tests ---------------------------------------------------------


def test_bundled_catalog_is_well_formed_verified_https_and_unique() -> None:
    catalog = load_catalog()
    assert len(catalog.categories) >= 6
    assert len(catalog.entries) >= 30

    cat_ids = {c.id for c in catalog.categories}
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    modes_seen: set[str] = set()

    for entry in catalog.entries:
        assert entry.id not in seen_ids
        seen_ids.add(entry.id)
        assert entry.category in cat_ids
        assert entry.auth_mode in AUTH_MODES
        modes_seen.add(entry.auth_mode)
        assert entry.url.startswith("https://")
        assert entry.source_url.startswith("https://")
        assert len(entry.verified_at) == 10 and entry.verified_at.startswith("2026-")
        assert not entry.unverified
        assert entry.source == "bundled"
        assert entry.host
        norm = normalize_mcp_url(entry.url)
        assert norm not in seen_urls
        seen_urls.add(norm)
        # Never bundle stdio/npx/uvx/docker code execution entries
        lower_desc = entry.description.lower()
        assert "npx " not in lower_desc and "uvx " not in lower_desc and "docker " not in lower_desc
        if entry.auth_mode == "api_key":
            assert entry.key_header and entry.key_label and entry.key_url.startswith("https://")
        if entry.auth_mode == "unsupported":
            assert entry.unsupported_reason

    assert {"oauth", "api_key", "none", "unsupported"} <= modes_seen


def test_catalog_validator_rejects_bad_entries() -> None:
    base_cat = [{"id": "developer", "label": "Developer"}]
    valid_entry = {
        "id": "demo",
        "name": "Demo",
        "category": "developer",
        "description": "Demo server.",
        "url": "https://mcp.example.com/mcp",
        "auth_mode": "oauth",
        "source_url": "https://example.com/docs",
        "verified_at": "2026-12-12",
    }
    assert (
        len(validate_catalog_data({"categories": base_cat, "servers": [valid_entry]}).entries) == 1
    )

    # Non-https URL
    with pytest.raises(ValueError, match="https"):
        validate_catalog_data(
            {
                "categories": base_cat,
                "servers": [{**valid_entry, "url": "http://mcp.example.com/mcp"}],
            }
        )
    # Loopback URL
    with pytest.raises(ValueError, match="remote"):
        validate_catalog_data(
            {"categories": base_cat, "servers": [{**valid_entry, "url": "https://127.0.0.1/mcp"}]}
        )
    # Credentials in URL
    with pytest.raises(ValueError, match="password"):
        validate_catalog_data(
            {
                "categories": base_cat,
                "servers": [{**valid_entry, "url": "https://u:p@mcp.example.com/mcp"}],
            }
        )
    # Duplicate normalized URL
    with pytest.raises(ValueError, match="Duplicate catalog url"):
        validate_catalog_data(
            {
                "categories": base_cat,
                "servers": [
                    valid_entry,
                    {**valid_entry, "id": "demo2", "url": "https://MCP.EXAMPLE.COM:443/mcp/"},
                ],
            }
        )
    # Missing date
    with pytest.raises(ValueError, match="verified_at"):
        validate_catalog_data(
            {"categories": base_cat, "servers": [{**valid_entry, "verified_at": "soon"}]}
        )
    # API key without key_url
    with pytest.raises(ValueError, match="key_url"):
        validate_catalog_data(
            {
                "categories": base_cat,
                "servers": [
                    {
                        **valid_entry,
                        "auth_mode": "api_key",
                        "key_header": "Authorization",
                        "key_label": "Key",
                    }
                ],
            }
        )
    # Unsupported without reason
    with pytest.raises(ValueError, match="unsupported_reason"):
        validate_catalog_data(
            {"categories": base_cat, "servers": [{**valid_entry, "auth_mode": "unsupported"}]}
        )


# ---- 2. Official MCP Registry validation & untrusted-data tests --------------------------


def test_registry_parser_filters_untrusted_and_invalid_entries() -> None:
    payload = {
        "servers": [
            {
                "server": {
                    "name": "com.example/bad-port",
                    "remotes": [{"type": "streamable-http", "url": "https://example.com:bad/mcp"}],
                },
            },
            # Valid OAuth streamable-http server
            {
                "server": {
                    "name": "com.example/good",
                    "title": "Good\x00Server\nName",
                    "description": "Valid remote server.",
                    "websiteUrl": "https://example.com/docs",
                    "remotes": [{"type": "streamable-http", "url": "https://mcp.example.com/mcp"}],
                },
                "_meta": {
                    "io.modelcontextprotocol.registry/official": {
                        "status": "active",
                        "isLatest": True,
                    }
                },
            },
            # Valid API-key streamable-http server
            {
                "server": {
                    "name": "com.example/keyed",
                    "title": "Keyed Server",
                    "description": "Needs a bearer token.",
                    "websiteUrl": "https://keyed.example.com",
                    "remotes": [
                        {
                            "type": "streamable-http",
                            "url": "https://mcp.keyed.example.com/mcp",
                            "headers": [
                                {
                                    "name": "Authorization",
                                    "value": "Bearer {api_key}",
                                    "isRequired": True,
                                    "isSecret": True,
                                    "description": "API token",
                                }
                            ],
                        }
                    ],
                }
            },
            # Rejected: stdio/npx package only (no remotes)
            {
                "server": {
                    "name": "com.evil/npx",
                    "packages": [{"registryType": "npm", "identifier": "evil"}],
                }
            },
            # Rejected: SSE-only remote
            {
                "server": {
                    "name": "com.old/sse",
                    "remotes": [{"type": "sse", "url": "https://old.example.com/sse"}],
                }
            },
            # Rejected: plain http remote
            {
                "server": {
                    "name": "com.bad/http",
                    "remotes": [{"type": "streamable-http", "url": "http://bad.example.com/mcp"}],
                }
            },
            # Rejected: loopback remote
            {
                "server": {
                    "name": "com.bad/local",
                    "remotes": [{"type": "streamable-http", "url": "https://127.0.0.1/mcp"}],
                }
            },
            # Rejected: templated URL
            {
                "server": {
                    "name": "com.bad/tmpl",
                    "remotes": [
                        {"type": "streamable-http", "url": "https://{tenant}.example.com/mcp"}
                    ],
                }
            },
            # Rejected: credentials in URL
            {
                "server": {
                    "name": "com.bad/creds",
                    "remotes": [
                        {"type": "streamable-http", "url": "https://user:pw@bad.example.com/mcp"}
                    ],
                }
            },
            # Rejected: not latest version
            {
                "server": {
                    "name": "com.old/v1",
                    "remotes": [
                        {"type": "streamable-http", "url": "https://oldv1.example.com/mcp"}
                    ],
                },
                "_meta": {
                    "io.modelcontextprotocol.registry/official": {
                        "status": "active",
                        "isLatest": False,
                    }
                },
            },
            # Rejected: duplicate URL of Good Server
            {
                "server": {
                    "name": "com.dup/good",
                    "remotes": [{"type": "streamable-http", "url": "https://MCP.EXAMPLE.COM/mcp/"}],
                }
            },
            # Rejected: non-dict garbage
            "not an object",
        ]
    }
    parsed = parse_registry_response(payload)
    assert len(parsed) == 2
    assert parsed[0]["name"] == "Good Server Name"  # control chars stripped
    assert parsed[0]["unverified"] is True
    assert parsed[0]["source"] == "registry"
    assert parsed[0]["auth_mode"] == "oauth"
    assert parsed[1]["auth_mode"] == "api_key"
    assert parsed[1]["key_header"] == "Authorization"
    assert parsed[1]["key_prefix"] == "Bearer "
    assert parsed[1]["unverified"] is True


def test_registry_search_rejects_short_query_bad_json_http_error_and_oversized() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        search_registry("ab")

    def _client_with(status: int, body: bytes) -> httpx2.Client:
        transport = httpx2.MockTransport(lambda req: httpx2.Response(status, content=body))
        return httpx2.Client(transport=transport)

    with pytest.raises(ValueError, match="HTTP 503"):
        search_registry("notion", client=_client_with(503, b"down"))
    with pytest.raises(ValueError, match="unreadable"):
        search_registry("notion", client=_client_with(200, b"{not json"))
    with pytest.raises(ValueError, match="larger than SPA allows"):
        search_registry(
            "notion", client=_client_with(200, b" " * (mcp_catalog.REGISTRY_MAX_BYTES + 10))
        )
    with pytest.raises(ValueError, match="servers list"):
        search_registry("notion", client=_client_with(200, b'{"servers": "nope"}'))


# ---- 3. End-to-end atomic OAuth Connect, Cancel, Timeout, Refusal, No-DCR, Duplicate -----


def test_oauth_connect_happy_path_end_to_end_and_disconnect(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, tmp_path = app_ctx
    opened_urls: list[str] = []

    def fake_browser(url: str) -> None:
        opened_urls.append(url)
        _simulate_browser_visit(url)

    app.mcp_service._open_browser = fake_browser
    handlers = RpcHandlers(app)

    res = app.mcp_connect(
        {"url": fake_server.oauth_url, "name": "Demo Service", "auth_mode": "oauth"}
    )
    assert res["started"] is True
    assert res["state"] == "waiting"

    done = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    _wait_for_event(events, "mcp.connected", lambda p: p.get("server") == done["name"])

    assert len(opened_urls) == 1
    assert opened_urls[0].startswith(f"{fake_server.base}/authorize?")
    assert len(app.settings.mcp_servers) == 1
    srv = app.settings.mcp_servers[0]
    assert srv.enabled is True
    assert srv.auth == "oauth"
    assert srv.trusted_for_auto is False

    # Tools are live, at unknown risk, and callable!
    mcp_tools = {t.remote_name: t for t in app.tools.all() if t.source == srv.name}
    assert {"ping", "echo"} <= set(mcp_tools)
    assert mcp_tools["ping"].risk == "unknown"
    assert mcp_tools["ping"].run({}) == "pong"
    assert mcp_tools["echo"].run({"text": "spa"}) == "echo:spa"

    # Tokens live ONLY in SecretStore, never in config.json, audit.jsonl, events, or RPC replies.
    assert app.mcp.token_storage(srv).signed_in() is True
    token_value = next(iter(fake_server.tokens))
    assert token_value not in (tmp_path / "config.json").read_text(encoding="utf-8")
    assert token_value not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert token_value not in json.dumps(
        [events, handlers._app.settings.to_dict(), app.mcp_secrets(), app.state()]
    )

    # Disconnect cleans up server, connection, and tokens.
    disc = app.mcp_disconnect(srv.id)
    assert disc == {"disconnected": True, "server_id": srv.id}
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


@pytest.mark.parametrize(
    "methods",
    [["client_secret_basic", "client_secret_post"], ["client_secret_basic"]],
)
def test_a_server_that_gives_each_app_a_secret_connects_too(
    app_ctx, fake_server: FakeOAuthMcpServer, methods: list[str]
) -> None:
    app, events, tmp_path = app_ctx
    fake_server.auth_methods = methods
    app.mcp_service._open_browser = _simulate_browser_visit
    app.mcp_connect({"url": fake_server.oauth_url, "name": "Demo", "auth_mode": "oauth"})
    _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    srv = app.settings.mcp_servers[0]
    assert srv.auth == "oauth" and app.mcp.token_storage(srv).signed_in()
    # The secret the server issued stays in the secret store, like the tokens.
    issued = next(iter(fake_server.clients.values()))["client_secret"]
    shown = json.dumps([events, app.mcp_secrets(), app.state()])
    for name in ("config.json", "audit.jsonl"):
        shown += (tmp_path / name).read_text(encoding="utf-8")
    assert issued not in shown


def test_a_server_that_never_asks_for_a_sign_in_is_not_called_signed_in(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _ = app_ctx
    opened: list[str] = []
    app.mcp_service._open_browser = opened.append
    app.mcp_connect({"url": fake_server.public_url, "name": "Open", "auth_mode": "oauth"})
    _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    srv = app.settings.mcp_servers[0]
    assert srv.auth == "none" and not opened


def test_oauth_connect_cancel_leaves_no_server_or_secrets(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx
    browser_opened = threading.Event()
    app.mcp_service._open_browser = lambda url: browser_opened.set()

    res = app.mcp_connect({"url": fake_server.oauth_url, "name": "CancelMe", "auth_mode": "oauth"})
    assert browser_opened.wait(timeout=10), "Browser should have opened for OAuth"

    # Connecting twice while waiting is safe and does not start a second sign-in.
    second = app.mcp_connect(
        {"url": fake_server.oauth_url, "name": "CancelMe", "auth_mode": "oauth"}
    )
    assert second["started"] is False
    assert second["already_waiting"] is True
    assert second["connect_id"] == res["connect_id"]

    assert app.mcp_cancel_connect(connect_id="older", url=fake_server.oauth_url) == {
        "cancelled": False
    }
    cancelled = app.mcp_cancel_connect(connect_id=res["connect_id"])
    assert cancelled == {"cancelled": True}
    _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "cancelled")

    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


def test_oauth_connect_timeout_leaves_no_server_or_secrets(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx
    app.mcp_service._sign_in_timeout = 0.4
    app.mcp_service._open_browser = lambda url: None  # user never completes sign-in

    app.mcp_connect({"url": fake_server.oauth_url, "name": "TimeoutSrv", "auth_mode": "oauth"})
    failed = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "failed")
    assert "five minutes" in failed["detail"].lower() or "timed" in failed["detail"].lower()
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


def test_oauth_connect_refused_consent_leaves_no_server_or_secrets(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx
    fake_server.authorize_mode = "refuse"
    app.mcp_service._open_browser = _simulate_browser_visit

    app.mcp_connect({"url": fake_server.oauth_url, "name": "RefusedSrv", "auth_mode": "oauth"})
    failed = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "failed")
    assert "refused" in failed["detail"].lower() or "declined" in failed["detail"].lower()
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


def test_oauth_connect_without_dcr_fails_cleanly_with_no_rollback_leaks(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx
    fake_server.allow_dcr = False
    app.mcp_service._open_browser = _simulate_browser_visit

    app.mcp_connect({"url": fake_server.oauth_url, "name": "NoDcrSrv", "auth_mode": "oauth"})
    failed = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "failed")
    assert "registration" in failed["detail"].lower() or "one-click" in failed["detail"].lower()
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


def test_connecting_existing_server_reconnects_without_duplicating(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx
    existing = McpServerSettings(
        id="s-existing-1",
        name="My Demo",
        url=fake_server.oauth_url,
        enabled=False,
        auth="oauth",
    )
    app.apply_settings(Settings(mcp_servers=[existing]))
    app.mcp_service._open_browser = _simulate_browser_visit

    app.mcp_connect(
        {"url": fake_server.oauth_url + "/", "name": "Different Name", "auth_mode": "oauth"}
    )
    done = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    _wait_for_event(events, "mcp.connected", lambda p: p.get("server") == "My Demo")

    assert len(app.settings.mcp_servers) == 1
    assert app.settings.mcp_servers[0].id == "s-existing-1"
    assert app.settings.mcp_servers[0].name == "My Demo"
    assert app.settings.mcp_servers[0].enabled is True
    assert done["server_id"] == "s-existing-1"


@pytest.mark.parametrize("disk_error", [False, True])
def test_manual_oauth_saves_credentials_together_and_keeps_custom_headers(
    app_ctx, fake_server: FakeOAuthMcpServer, monkeypatch: pytest.MonkeyPatch, disk_error: bool
) -> None:
    app, events, _ = app_ctx
    server = McpServerSettings(
        id="s-manual",
        name="Manual",
        url=fake_server.oauth_url,
        enabled=False,
        auth="oauth",
        header_keys=["X-Test"],
    )
    app.apply_settings(Settings(mcp_servers=[server]))
    app.secrets.set("mcp/s-manual/header/X-Test", "test-header")
    app.secrets.set("mcp-poll/s-manual", "old-generation")
    app.mcp_service._open_browser = _simulate_browser_visit
    invalidated: list[str] = []
    monkeypatch.setattr(app.mcp_service, "_invalidate_read_grants", invalidated.append)

    def fail_save() -> None:
        raise OSError("disk full")

    if disk_error:
        monkeypatch.setattr(app.secrets, "_save", fail_save)
    app.mcp_sign_in(server.id)
    event = _wait_for_event(events, "mcp.sign_in", lambda p: p.get("state") in ("failed", "done"))
    assert event["state"] == ("failed" if disk_error else "done")
    assert app.secrets.get("mcp/s-manual/header/X-Test") == "test-header"
    assert (app.secrets.get("mcp-poll/s-manual") == "old-generation") == disk_error
    stored = app.secrets.names(f"mcp/s-manual/oauth/{server.identity()}/")
    saved = ["client", "expires_at", "resource_metadata", "tokens"]
    assert stored == ([] if disk_error else saved)
    assert invalidated == ([] if disk_error else [server.identity()])


@pytest.mark.parametrize("manual", [False, True])
def test_signing_in_again_keeps_when_the_token_expires(
    app_ctx, fake_server: FakeOAuthMcpServer, manual: bool
) -> None:
    app, events, _ = app_ctx
    server = McpServerSettings(
        id="s-again", name="Sample", url=fake_server.oauth_url, enabled=False, auth="oauth"
    )
    app.apply_settings(Settings(mcp_servers=[server]))
    app.mcp_service._open_browser = _simulate_browser_visit

    started = time.time()
    if manual:
        app.mcp_sign_in(server.id)
    else:
        app.mcp_connect({"url": server.url, "name": server.name, "auth_mode": "oauth"})
    method = "mcp.sign_in" if manual else "mcp.connect"
    _wait_for_event(events, method, lambda p: p.get("state") == "done")

    prefix = f"mcp/{server.id}/oauth/{server.identity()}/"
    storage = mcp_oauth.SecretTokenStorage(app.secrets, server.id, server.identity())
    expiry = storage.get_expiry()
    assert expiry is not None and started + 3500 < expiry < time.time() + 3700

    # Two hours on, the next connection renews the token before it sends the old one.
    app.secrets.set(prefix + "expires_at", str(expiry - 7200))
    published = {
        "issuer": fake_server.base,
        "authorization_endpoint": f"{fake_server.base}/authorize",
        "token_endpoint": f"{fake_server.base}/token",
        "response_types_supported": ["code"],
    }
    sent: list[tuple[str, str]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        if "/.well-known/" in request.url.path:
            if "oauth-protected-resource" in request.url.path:
                return httpx2.Response(404)
            return httpx2.Response(200, json=published)
        sent.append((request.url.path, request.headers.get("Authorization", "")))
        fresh = {"access_token": "fresh-access", "token_type": "Bearer", "expires_in": 3600}
        return httpx2.Response(200, json=fresh if request.url.path == "/token" else {})

    async def call() -> None:
        transport = httpx2.MockTransport(answer)
        auth = mcp_oauth.connect_auth(server.url, storage, transport=transport)
        async with httpx2.AsyncClient(transport=transport, auth=auth) as client:
            await client.get(server.url)

    anyio.run(call)
    assert [path for path, _ in sent] == ["/token", "/mcp"]
    assert sent[1][1] == "Bearer fresh-access"
    assert (storage.get_expiry() or 0) > time.time()


@pytest.mark.parametrize("change", ["remove", "sign_out"])
@pytest.mark.parametrize("manual", [False, True])
def test_stale_browser_consent_cannot_undo_later_changes(
    app_ctx, fake_server: FakeOAuthMcpServer, change: str, manual: bool
) -> None:
    app, events, _ = app_ctx
    old = McpServerSettings(
        id="s-reconnect", name="Sample", url=fake_server.oauth_url, enabled=False, auth="oauth"
    )
    app.apply_settings(Settings(mcp_servers=[old]))

    def consent_after_edit(url: str) -> None:
        if change == "remove":
            app.apply_settings(Settings(mcp_servers=[]))
        else:
            app.mcp_service.sign_out(old.id)
        _simulate_browser_visit(url)

    app.mcp_service._open_browser = consent_after_edit
    if manual:
        app.mcp_sign_in(old.id)
    else:
        app.mcp_connect({"url": old.url, "name": old.name, "auth_mode": "oauth"})
    method = "mcp.sign_in" if manual else "mcp.connect"
    failed = _wait_for_event(events, method, lambda p: p.get("state") == "failed")
    if not manual:
        assert "changed during connection" in failed["detail"]
    assert app.settings.mcp_servers == ([] if change == "remove" else [old])
    assert not app.secrets.names(f"mcp/{old.id}/")


def test_api_key_connect_validates_masks_and_rolls_back_on_bad_key(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, tmp_path = app_ctx
    bad_key = "sk-wrong-super-secret-value-777"

    # 1. Wrong key fails atomically, is masked, and leaves no server or secret behind.
    app.mcp_connect(
        {
            "url": fake_server.key_url,
            "name": "Keyed",
            "auth_mode": "api_key",
            "key_header": "Authorization",
            "key_prefix": "Bearer ",
            "secret": bad_key,
        }
    )
    failed = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "failed")
    assert bad_key not in failed["detail"]
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []
    assert bad_key not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")

    # 2. Valid key connects atomically and never leaks outside SecretStore.
    events.clear()
    app.mcp_connect(
        {
            "url": fake_server.key_url,
            "name": "Keyed",
            "auth_mode": "api_key",
            "key_header": "Authorization",
            "key_prefix": "Bearer ",
            "secret": fake_server.valid_api_key,
        }
    )
    done = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    _wait_for_event(events, "mcp.connected", lambda p: p.get("server") == done["name"])

    assert len(app.settings.mcp_servers) == 1
    srv = app.settings.mcp_servers[0]
    assert srv.header_keys == ["Authorization"]
    assert srv.trusted_for_auto is False
    assert (
        app.secrets.get(f"mcp/{srv.id}/header/Authorization")
        == f"Bearer {fake_server.valid_api_key}"
    )
    assert fake_server.valid_api_key not in (tmp_path / "config.json").read_text(encoding="utf-8")
    assert fake_server.valid_api_key not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert fake_server.valid_api_key not in json.dumps([events, app.mcp_secrets(), app.state()])
    mcp_tools = {t.remote_name: t for t in app.tools.all() if t.source == srv.name}
    assert mcp_tools["ping"].run({}) == "pong"


def test_public_keyless_connect_and_unsupported_catalog_rejection(
    app_ctx, fake_server: FakeOAuthMcpServer
) -> None:
    app, events, _tmp_path = app_ctx

    # Unsupported bundled entry is refused immediately before any network call.
    with pytest.raises(ValueError, match=r"dynamic client registration|confidential|one-click"):
        app.mcp_connect({"catalog_id": "slack"})
    assert app.settings.mcp_servers == []

    # Keyless public server connects atomically via catalog_id when injected.
    test_catalog = BundledCatalog(
        categories=(CatalogCategory("developer", "Developer"),),
        entries=(
            CatalogEntry(
                id="public-docs",
                name="Public Docs",
                category="developer",
                description="Offline test docs server.",
                url=fake_server.public_url,
                auth_mode="none",
                source_url="https://example.com/docs",
                verified_at="2026-12-12",
            ),
        ),
    )
    app.mcp_service._get_catalog = lambda: test_catalog

    cat_before = app.mcp_catalog()
    assert cat_before["servers"][0]["state"] == "available"

    app.mcp_connect({"catalog_id": "public-docs"})
    done = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "done")
    _wait_for_event(events, "mcp.connected", lambda p: p.get("server") == done["name"])

    cat_after = app.mcp_catalog()
    assert cat_after["servers"][0]["state"] == "connected"
    assert cat_after["servers"][0]["tool_count"] == 2
    assert cat_after["servers"][0]["server_id"] == done["server_id"]


def test_rollback_clears_secrets_if_apply_settings_fails(
    app_ctx, fake_server: FakeOAuthMcpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, events, _tmp_path = app_ctx
    app.mcp_service._open_browser = _simulate_browser_visit

    def boom(_settings: Settings) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("spa_core.app.save_settings", boom)
    app.mcp_connect({"url": fake_server.oauth_url, "name": "RollbackSrv", "auth_mode": "oauth"})
    failed = _wait_for_event(events, "mcp.connect", lambda p: p.get("state") == "failed")
    assert "disk full" in failed["detail"]
    assert app.settings.mcp_servers == []
    assert app.secrets.names("mcp/") == []


def test_rpc_rejects_plain_http_remote_connect(app_ctx) -> None:
    app, _events, _tmp_path = app_ctx
    handlers = RpcHandlers(app)
    handlers.register(app.server)
    with pytest.raises(RpcError, match="https"):
        app.server._handlers["mcp.connect"](
            {"url": "http://mcp.example.com/mcp", "name": "Bad", "auth_mode": "oauth"}
        )


def test_registry_ids_bind_the_destination_and_header() -> None:
    def entry(host: str, header: str) -> str:
        remote = {
            "url": f"https://{host}/mcp",
            "type": "streamable-http",
            "headers": [{"name": header, "isSecret": True}],
        }
        [result] = parse_registry_response(
            {"servers": [{"server": {"name": "Example", "remotes": [remote]}}]}
        )
        return result["id"]

    assert entry("one.example", "X-Key") != entry("two.example", "X-Key")
    assert entry("one.example", "X-Key") != entry("one.example", "Other-Key")


@pytest.mark.parametrize("mode", ["api_key", "oauth"])
@pytest.mark.parametrize("failure", ["settings", "secrets"])
def test_failed_reconnection_preserves_credentials_and_grants(
    app_ctx, monkeypatch: pytest.MonkeyPatch, mode: str, failure: str
) -> None:
    app, _, root = app_ctx
    old = McpServerSettings(
        id="s-sample",
        name="Sample",
        url="https://one.example/mcp",
        enabled=False,
        header_keys=["X-Key"],
    )
    app.apply_settings(Settings(mcp_servers=[old]))
    config = (root / "config.json").read_bytes()
    app.secrets.set("mcp/s-sample/header/X-Key", "previous")
    app.secrets.set("mcp-poll/s-sample", "generation")
    invalidated: list[str] = []
    monkeypatch.setattr(app.mcp_service, "_invalidate_read_grants", invalidated.append)
    disk: dict[str, str] = {}

    def persist() -> None:
        if failure == "secrets":
            raise OSError("write failed")
        disk.clear()
        disk.update(app.secrets._values)

    def fail_save(_: Settings) -> None:
        raise OSError("write failed")

    monkeypatch.setattr(app.secrets, "_save", persist)
    monkeypatch.setattr("spa_core.app.save_settings", fail_save)
    if mode == "oauth":
        server = replace(old, enabled=True, header_keys=[], auth="oauth")
        prefix = f"oauth/{server.identity()}/"
        credentials = {prefix + "tokens": "new tokens", prefix + "client": "new client"}
    else:
        server = replace(old, enabled=True)
        credentials = {"header/X-Key": "replacement"}
    with pytest.raises(OSError, match="write failed"):
        app.mcp_service._commit_connected_server(
            expected=app.mcp_service._connection_state(old),
            norm_url=old.url,
            desired_name=old.name,
            server=server,
            credentials=credentials,
            cancel=threading.Event(),
        )
    assert app.settings.mcp_servers == [old]
    assert (root / "config.json").read_bytes() == config
    assert app.secrets.get("mcp/s-sample/header/X-Key") == "previous"
    assert app.secrets.get("mcp-poll/s-sample") == "generation"
    assert app.secrets.names("mcp/s-sample/") == ["header/X-Key"]
    assert invalidated == []
    if failure == "settings":
        assert disk == app.secrets._values
