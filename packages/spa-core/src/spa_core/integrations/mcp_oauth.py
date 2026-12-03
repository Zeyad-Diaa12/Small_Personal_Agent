"""Signing in to remote MCP servers through the browser (OAuth, ADR-0031).

Only the user starts a sign-in, with the Sign in button. SPA then listens on 127.0.0.1 on a
free port for the one redirect back, opens the server's sign-in page in the system browser
and waits up to five minutes. The SDK checks the ``state`` value and exchanges the code; the
tokens and the client registration go to the secret store, never to config.json.

When a server's tokens are missing or can no longer be refreshed, connecting fails with
``SignInNeeded``: SPA never opens a browser on its own.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

from spa_core.config.settings import is_loopback_url
from spa_core.storage.secrets import SecretStore

SIGN_IN_TIMEOUT = 300.0  # seconds the user has to finish signing in
MAX_REQUEST = 8192  # bytes of the browser's redirect request SPA reads
# Used only to register; SPA refuses to run the browser flow while connecting.
_NO_REDIRECT = "http://127.0.0.1/callback"
TIMEOUT = httpx2.Timeout(30.0, read=300.0)  # the MCP SDK's own defaults
DONE_PAGE = (
    "<!doctype html><meta charset=utf-8><title>SPA</title>"
    "<body style='font:16px system-ui;margin:3em'><h1>{title}</h1><p>{text}</p></body>"
)


class SignInNeeded(Exception):
    """The server wants the user to sign in, from Settings > MCP servers."""


class SignInFailed(Exception):
    """The sign-in did not finish: refused, timed out or the server answered wrongly."""


class SecretTokenStorage:
    """The SDK's token storage, kept in SPA's secret store under the server's id."""

    def __init__(self, secrets: SecretStore, server_id: str, identity: str = "") -> None:
        self._secrets = secrets
        self._prefix = f"mcp/{server_id}/oauth/" + (f"{identity}/" if identity else "")

    async def get_tokens(self) -> OAuthToken | None:
        raw = self._secrets.get(self._prefix + "tokens")
        return OAuthToken.model_validate_json(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._secrets.set(self._prefix + "tokens", tokens.model_dump_json())

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._secrets.get(self._prefix + "client")
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._secrets.set(self._prefix + "client", client_info.model_dump_json())

    def signed_in(self) -> bool:
        return self._secrets.get(self._prefix + "tokens") is not None

    def forget_client(self) -> None:
        """A new sign-in registers again: the old registration named another port."""
        self._secrets.delete(self._prefix + "client")

    def sign_out(self) -> None:
        self._secrets.delete_prefix(self._prefix)


def _metadata(redirect: str) -> OAuthClientMetadata:
    return OAuthClientMetadata(
        client_name="SPA (Small Personal Agent)",
        redirect_uris=[redirect],  # type: ignore[list-item]
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",  # noqa: S106 - a public client has no secret
    )


async def _no_browser(url: str) -> None:
    raise SignInNeeded("sign in from Settings > MCP servers")


async def _no_callback() -> AuthorizationCodeResult:
    raise SignInNeeded("sign in from Settings > MCP servers")


def connect_auth(url: str, storage: SecretTokenStorage) -> OAuthClientProvider:
    """The auth for normal connections: uses and refreshes saved tokens, never the browser."""
    return OAuthClientProvider(url, _metadata(_NO_REDIRECT), storage, _no_browser, _no_callback)


async def sign_in(
    url: str,
    storage: SecretTokenStorage,
    open_browser: Callable[[str], Any],
    headers: dict[str, str] | None = None,
    timeout: float = SIGN_IN_TIMEOUT,
) -> None:
    """Runs one browser sign-in for the server at ``url`` and keeps its tokens."""
    multi = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=0)
    listener = multi.listeners[0]
    port = listener.extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610 - not Django
    redirect = f"http://127.0.0.1:{port}/callback"
    storage.forget_client()

    async def redirect_handler(auth_url: str) -> None:
        parts = urlsplit(auth_url)
        if parts.scheme != "https" and not (parts.scheme == "http" and is_loopback_url(auth_url)):
            raise SignInFailed("the server's sign-in page is not an https address")
        open_browser(auth_url)

    async def callback_handler() -> AuthorizationCodeResult:
        with anyio.fail_after(timeout):
            while True:
                result = await _one_request(listener)
                if result is not None:
                    return result

    provider = OAuthClientProvider(
        url, _metadata(redirect), storage, redirect_handler, callback_handler
    )
    try:
        http = httpx2.AsyncClient(auth=provider, headers=headers, timeout=TIMEOUT)
        async with http, Client(streamable_http_client(url, http_client=http)) as client:
            await client.list_tools()
    except TimeoutError as exc:
        raise SignInFailed("the sign-in was not finished within five minutes") from exc
    finally:
        await multi.aclose()


async def _one_request(listener: Any) -> AuthorizationCodeResult | None:
    """Reads one request from the browser; the result when it is the redirect back to SPA."""
    stream = await listener.accept()
    async with stream:
        data = b""
        try:
            with anyio.fail_after(10):
                while b"\r\n\r\n" not in data and len(data) < MAX_REQUEST:
                    data += await stream.receive(4096)
        except (TimeoutError, anyio.EndOfStream, anyio.BrokenResourceError):
            return None
        line = data.split(b"\r\n", 1)[0].decode("latin-1")
        parts = line.split(" ")
        target = urlsplit(parts[1]) if len(parts) == 3 and parts[0] == "GET" else None
        if target is None or target.path != "/callback":
            await _reply(stream, 404, "Not found", "This address is only for signing in to SPA.")
            return None
        query = {k: v[0] for k, v in parse_qs(target.query).items()}
        if "error" in query:
            await _reply(stream, 200, "Sign-in refused", "You can close this tab.")
            detail = query.get("error_description") or query["error"]
            raise SignInFailed(f"the server refused the sign-in: {detail[:200]}")
        if not query.get("code"):
            await _reply(stream, 400, "Something is missing", "Try signing in again from SPA.")
            return None
        await _reply(stream, 200, "Signed in", "SPA is connecting. You can close this tab.")
        return AuthorizationCodeResult(
            code=query["code"], state=query.get("state"), iss=query.get("iss")
        )


async def _reply(stream: Any, status: int, title: str, text: str) -> None:
    body = DONE_PAGE.format(title=title, text=text).encode()
    head = (
        f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode()
    with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
        await stream.send(head + body)
