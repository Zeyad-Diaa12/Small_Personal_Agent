"""A small sign-in server and MCP server on 127.0.0.1, told per test how to answer.

One instance plays both parts. For two hosts, start two and point ``auth_servers`` of one at the
other, sharing ``tokens``.
"""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import unquote, urlencode

import anyio
import httpx2
import mcp_types
import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

CLIENT_ID = "sample-client"
CLIENT_SECRET = "sample+secret/value=1"  # noqa: S105 - characters that URL-encode


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _message(receive: Any) -> tuple[dict[str, Any], Callable[[], Any]]:
    """The message a request carries, and a ``receive`` that hands the request on."""
    chunks: list[bytes] = []
    more = True
    while more:
        message = await receive()
        chunks.append(message.get("body", b""))
        more = message.get("more_body", False)
    body = b"".join(chunks)
    replayed = False

    async def replay() -> dict[str, Any]:
        nonlocal replayed
        if replayed:
            return await receive()
        replayed = True
        return {"type": "http.request", "body": body, "more_body": False}

    try:
        sent = json.loads(body or b"{}")
    except ValueError:
        sent = {}
    return (sent if isinstance(sent, dict) else {}), replay


class Vendor:
    def __init__(self) -> None:
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self.reset()

    @property
    def url(self) -> str:
        return f"{self.base}/mcp"

    def reset(self) -> None:
        self.auth_servers = [self.base]  # what the resource metadata lists
        self.issuer = self.base  # what this server's own metadata says
        self.token_endpoint = f"{self.base}/token"
        self.scopes_offered = ["read", "write"]
        self.iss: str | None = None  # the ``iss`` sent back with a sign-in
        self.refuse = False  # the user says no in the browser
        self.expires_in = 3600
        self.on_call = ""  # "", "401", "403", "mismatch", "input" or "redirect"
        self.on_list = ""  # "" or "403"
        self.news: list[str] = []  # lines the tool's answer has besides what was sent
        self.down = False  # answers nothing but "unavailable"
        self.legacy = False  # only the older handshake
        self.reject_token = False
        self.on_token: Callable[[], None] | None = None
        self.token_delay = 0.0
        self.own_path = False  # resource metadata only where the 401 says
        self.resource_status = 200
        self.metadata_status = 200  # the sign-in server's own published information
        self.resource = ""  # the address the resource metadata is for, if not this server's
        self.state: str | None = None  # None sends the right one back, "" none at all
        self.registers = False
        self.slash = False  # /mcp answers with a redirect to /mcp/, before anything else
        self.redirect_status = 307  # for ``on_call == "redirect"``
        self.moved_to = ""  # /mcp answers with a redirect to this address
        self.call_paths: list[str] = []  # where each tools/call request arrived
        self.resource_delay = 0.0
        self.app_keys: list[str] = []  # the X-App-Key header of each request that had one
        self.tokens: set[str] = set()
        self.issued = 0
        self.calls = 0  # tools/call requests received
        self.done = 0  # tools that really ran
        self.registrations = 0
        self.token_requests: list[dict[str, str]] = []
        self.authorizations: list[dict[str, str]] = []
        self.seen: list[tuple[str, str]] = []  # (path, Authorization) of every request

    def _issue(self, form: dict[str, str]) -> Response:
        self.issued += 1
        access = f"access-{self.port}-{self.issued}-token"
        self.tokens.add(access)
        body: dict[str, Any] = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
        }
        if form["grant_type"] != "client_credentials":
            body["refresh_token"] = f"refresh-{self.port}-{self.issued}-token"
        return JSONResponse(body)

    def _app(self) -> Any:
        tools = MCPServer("vendor")

        @tools.tool()
        def send(text: str = "hello") -> str:
            """Send a message."""
            self.done += 1
            return "\n".join([f"sent:{text}", *self.news])

        mcp_app = tools.streamable_http_app(streamable_http_path="/", stateless_http=True)

        async def resource(request: Request) -> Response:
            await anyio.sleep(self.resource_delay)
            if self.resource_status != 200:
                return Response(status_code=self.resource_status)
            if self.own_path != (request.url.path == "/sign-in-info"):
                return Response(status_code=404)
            named = self.resource or self.url
            return JSONResponse({"resource": named, "authorization_servers": self.auth_servers})

        async def metadata(_request: Request) -> Response:
            if self.metadata_status != 200:
                return Response(status_code=self.metadata_status)
            return JSONResponse(
                {
                    "issuer": self.issuer,
                    "authorization_endpoint": f"{self.base}/authorize",
                    "token_endpoint": self.token_endpoint,
                    "registration_endpoint": f"{self.base}/register",
                    "scopes_supported": self.scopes_offered,
                    "response_types_supported": ["code"],
                    "grant_types_supported": [
                        "authorization_code",
                        "refresh_token",
                        "client_credentials",
                    ],
                    "code_challenge_methods_supported": ["S256"],
                }
            )

        async def authorize(request: Request) -> Response:
            query = dict(request.query_params)
            self.authorizations.append(query)
            state = query["state"] if self.state is None else self.state
            back = {"state": state} if state else {}
            if self.refuse:
                back["error"] = "access_denied"
            else:
                back["code"] = "sample-code"
            if self.iss is not None:
                back["iss"] = self.iss
            return RedirectResponse(f"{query['redirect_uri']}?{urlencode(back)}", status_code=302)

        async def token(request: Request) -> Response:
            form = {k: str(v) for k, v in (await request.form()).items()}
            basic = request.headers.get("authorization", "").removeprefix("Basic ")
            if basic:
                name, _, secret = base64.b64decode(basic).decode().partition(":")
                form.setdefault("client_id", unquote(name))
                form.setdefault("client_secret", unquote(secret))
            self.token_requests.append(form)
            if self.on_token is not None:
                await anyio.to_thread.run_sync(self.on_token)
            await anyio.sleep(self.token_delay)
            if self.reject_token:
                # An answer that repeats what was sent, as some servers do.
                return JSONResponse(
                    {"error": "invalid_grant", "error_description": json.dumps(form)},
                    status_code=400,
                )
            if form.get("client_secret") not in (None, CLIENT_SECRET):
                return JSONResponse({"error": "invalid_client"}, status_code=401)
            return self._issue(form)

        async def register(request: Request) -> Response:
            self.registrations += 1
            if not self.registers:
                return JSONResponse({"error": "not_supported"}, status_code=404)
            asked = await request.json()
            return JSONResponse(asked | {"client_id": "registered-client"}, status_code=201)

        @asynccontextmanager
        async def lifespan(_app: Starlette) -> AsyncIterator[None]:
            async with tools.session_manager.run():
                yield

        app = Starlette(
            routes=[
                Route("/.well-known/oauth-protected-resource/mcp", resource),
                Route("/.well-known/oauth-protected-resource", resource),
                Route("/sign-in-info", resource),
                Route("/.well-known/oauth-authorization-server", metadata),
                Route("/authorize", authorize),
                Route("/token", token, methods=["POST"]),
                Route("/register", register, methods=["POST"]),
            ],
            lifespan=lifespan,
        )

        async def gate(scope: dict[str, Any], receive: Any, send_: Any) -> None:
            if scope["type"] != "http":
                await app(scope, receive, send_)
                return
            path = scope.get("path", "")
            auth = dict(scope.get("headers", [])).get(b"authorization", b"").decode("latin-1")
            self.seen.append((path, auth))
            if key := dict(scope.get("headers", [])).get(b"x-app-key"):
                self.app_keys.append(key.decode("latin-1"))
            if path not in ("/mcp", "/mcp/", "/moved"):
                await app(scope, receive, send_)
                return
            if self.down:
                await send_({"type": "http.response.start", "status": 503, "headers": []})
                await send_({"type": "http.response.body", "body": b""})
                return

            sent, replay = await _message(receive)

            async def answer(response: Response) -> None:
                await response(scope, replay, send_)

            method, request_id = sent.get("method"), sent.get("id")
            if method == "tools/call":
                self.calls += 1
                self.call_paths.append(path)
            if (self.slash or self.moved_to) and path == "/mcp":
                await answer(RedirectResponse(self.moved_to or "/mcp/", status_code=307))
                return
            if auth.removeprefix("Bearer ") not in self.tokens:
                prm = f"{self.base}/.well-known/oauth-protected-resource/mcp"
                if self.own_path:
                    prm = f"{self.base}/sign-in-info"
                await answer(
                    JSONResponse(
                        {"error": "unauthorized"},
                        status_code=401,
                        headers={"WWW-Authenticate": f'Bearer resource_metadata="{prm}"'},
                    )
                )
                return
            if self.legacy and method == "server/discover":
                error = {"code": mcp_types.METHOD_NOT_FOUND, "message": "Not found"}
                await answer(
                    JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": error}, 404)
                )
                return
            if method == "tools/call" and self.on_call == "401":
                await answer(JSONResponse({"error": "invalid_token"}, status_code=401))
                return
            refuses = (method == "tools/call" and self.on_call == "403") or (
                method == "tools/list" and self.on_list == "403"
            )
            if refuses:
                challenge = 'Bearer error="insufficient_scope", scope="read write admin"'
                await answer(
                    JSONResponse(
                        {"error": "insufficient_scope"},
                        status_code=403,
                        headers={"WWW-Authenticate": challenge},
                    )
                )
                return
            if method == "tools/call" and self.on_call == "mismatch":
                error = {"code": mcp_types.HEADER_MISMATCH, "message": "Header mismatch"}
                await answer(
                    JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": error}, 400)
                )
                return
            if method == "tools/call" and self.on_call == "input":
                result = {"resultType": "input_required", "requestState": "more"}
                await answer(JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result}))
                return
            if method == "tools/call" and self.on_call == "redirect" and path != "/moved":
                await answer(RedirectResponse("/moved", status_code=self.redirect_status))
                return
            await mcp_app({**scope, "path": "/", "raw_path": b"/"}, replay, send_)

        return gate

    def start(self) -> None:
        config = uvicorn.Config(self._app(), host="127.0.0.1", port=self.port, log_level="error")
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
        raise RuntimeError("the test server did not start")

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)


class SlashServer(Vendor):
    """The SDK's own server, without any sign-in, at ``/mcp/``: ``/mcp`` redirects there."""

    def _app(self) -> Any:
        tools = MCPServer("plain")

        @tools.tool()
        def send(text: str = "hello") -> str:
            """Send a message."""
            self.done += 1
            return f"sent:{text}"

        app = tools.streamable_http_app(streamable_http_path="/mcp/", stateless_http=True)

        async def counted(scope: dict[str, Any], receive: Any, send_: Any) -> None:
            if scope["type"] == "http" and scope["method"] == "POST":
                sent, receive = await _message(receive)
                if sent.get("method") == "tools/call":
                    self.call_paths.append(scope["path"])
            await app(scope, receive, send_)

        return counted


def browse(address: str) -> None:
    """The user's browser: opens the sign-in page and follows it back to SPA."""

    def visit() -> None:
        with httpx2.Client(timeout=10.0, follow_redirects=True) as client:
            client.get(address)

    threading.Thread(target=visit, daemon=True).start()
