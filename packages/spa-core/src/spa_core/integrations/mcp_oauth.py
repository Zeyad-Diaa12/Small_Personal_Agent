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
import json
import threading
import time
from collections.abc import AsyncGenerator, Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.auth import (
    OAuthClientProvider,
    OAuthFlowError,
    OAuthTokenError,
)
from mcp.client.auth import (
    OAuthRegistrationError as OAuthRegistrationError,
)
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

from spa_core.shared.oauth_page import Tone, render_oauth_page
from spa_core.shared.urls import is_loopback_url
from spa_core.storage.secrets import SecretStore

SIGN_IN_TIMEOUT = 300.0  # seconds the user has to finish signing in
MAX_REQUEST = 8192  # bytes of the browser's redirect request SPA reads
# Used only to register; SPA refuses to run the browser flow while connecting.
_NO_REDIRECT = "http://127.0.0.1/callback"
# How SPA can register, best first: without a secret, or with one the server issues.
_CLIENT_KINDS = ("none", "client_secret_post", "client_secret_basic")
# Who is asking, for the server's own consent page: SPA's public page and icon. A release tag keeps
# the icon's address working when files move. SPA never loads these itself (ADR-0068).
CLIENT_PAGE = "https://github.com/Zeyad-Diaa12/Small_Personal_Agent"
CLIENT_LOGO = (
    "https://raw.githubusercontent.com/Zeyad-Diaa12/Small_Personal_Agent/v0.3.1-preview/"
    "companion/src-tauri/icons/128x128%402x.png"
)
_LOOKS = ("client_uri", "logo_uri")
TIMEOUT = httpx2.Timeout(30.0, read=300.0)  # the MCP SDK's own defaults


class SignInNeeded(Exception):
    """The server wants the user to sign in, from Settings > MCP servers."""


class SignInFailed(Exception):
    """The sign-in did not finish: refused, timed out or the server answered wrongly."""


class SignInCancelled(SignInFailed):
    """The user cancelled the sign-in before it finished."""


def _unwrap_group(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return exc


def _raise_mapped(exc: BaseException, *, timeout_msg: str) -> None:
    inner = _unwrap_group(exc)
    if isinstance(inner, SignInFailed):
        raise inner from exc
    if isinstance(inner, TimeoutError):
        raise SignInFailed(timeout_msg) from exc
    if isinstance(inner, OAuthRegistrationError):
        raise SignInFailed(
            "this server does not support one-click sign-in (automatic client registration failed)"
        ) from exc
    if isinstance(inner, (OAuthFlowError, OAuthTokenError)):
        raise SignInFailed(str(inner) or "the server could not complete sign-in") from exc
    raise exc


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
        if tokens.expires_in is not None and tokens.expires_in > 0:
            self._secrets.set(self._prefix + "expires_at", str(time.time() + tokens.expires_in))
        else:
            self._secrets.delete(self._prefix + "expires_at")

    def get_expiry(self) -> float | None:
        raw = self._secrets.get(self._prefix + "expires_at")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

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
        client_uri=CLIENT_PAGE,  # type: ignore[arg-type]
        logo_uri=CLIENT_LOGO,  # type: ignore[arg-type]
        redirect_uris=[redirect],  # type: ignore[list-item]
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",  # noqa: S106 - a public client has no secret
    )


class _Provider(OAuthClientProvider):
    """Registers the way the server accepts. SPA asks to be a public client; a server that only
    gives out clients with a secret gets asked for one of those, and the secret it issues stays in
    the secret store with the tokens (ADR-0068). The page and icon are only for show, so a server
    that refuses them gets asked once more without them.

    In non-interactive mode (``connect_auth``), also restores persisted token expiry on startup
    and refreshes expired access tokens using the discovered ``token_endpoint`` on a 401 before
    giving up with ``SignInNeeded``."""

    def __init__(self, *args: Any, non_interactive: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._non_interactive = non_interactive
        self._tried_401_refresh = False
        self._refreshing_on_401 = False

    async def _initialize(self) -> None:
        await super()._initialize()
        # Only prime token_expiry_time once oauth_metadata is known; otherwise oauth2's
        # pre-request refresh would guess `<server>/token` before PRM/OASM discovery and clear
        # the stored refresh token on a 404. With metadata undiscovered, a 401 discovers the real
        # token_endpoint first and `_perform_authorization` refreshes cleanly against it.
        if self.context.oauth_metadata is not None and self.context.current_tokens is not None:
            get_expiry = getattr(self.context.storage, "get_expiry", None)
            if callable(get_expiry):
                expiry = get_expiry()
                if isinstance(expiry, (int, float)):
                    self.context.token_expiry_time = float(expiry)

    async def _perform_authorization(self) -> httpx2.Request:
        if (
            self._non_interactive
            and not self._tried_401_refresh
            and self.context.can_refresh_token()
        ):
            self._tried_401_refresh = True
            self._refreshing_on_401 = True
            return await self._refresh_token()
        return await super()._perform_authorization()

    async def _handle_token_response(self, response: httpx2.Response) -> None:
        if self._refreshing_on_401:
            self._refreshing_on_401 = False
            ok = await self._handle_refresh_response(response)
            if not ok:
                raise SignInNeeded("sign in from Settings > MCP servers")
            return
        await super()._handle_token_response(response)

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        self._tried_401_refresh = False
        self._refreshing_on_401 = False
        flow = super().async_auth_flow(request)
        try:
            outgoing = await anext(flow)
            while True:
                sent = self._as_offered(outgoing)
                response = yield sent
                if response.status_code in (400, 422) and self._registers(sent):
                    body = json.loads(sent.content)
                    plain = {k: v for k, v in body.items() if k not in _LOOKS}
                    if plain != body:
                        response = yield httpx2.Request("POST", sent.url, json=plain)
                outgoing = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
            self._refreshing_on_401 = False
            await flow.aclose()

    def _registers(self, request: httpx2.Request) -> bool:
        metadata = self.context.oauth_metadata
        return metadata is not None and request.url == str(metadata.registration_endpoint or "")

    def _as_offered(self, request: httpx2.Request) -> httpx2.Request:
        metadata = self.context.oauth_metadata
        if metadata is None or not self._registers(request):
            return request
        offered = metadata.token_endpoint_auth_methods_supported or ["none"]
        method = next((m for m in _CLIENT_KINDS if m in offered), None)
        if method in (None, "none"):
            return request
        body = json.loads(request.content) | {"token_endpoint_auth_method": method}
        return httpx2.Request("POST", request.url, json=body)


async def _no_browser(url: str) -> None:
    raise SignInNeeded("sign in from Settings > MCP servers")


async def _no_callback() -> AuthorizationCodeResult:
    raise SignInNeeded("sign in from Settings > MCP servers")


def connect_auth(url: str, storage: SecretTokenStorage) -> OAuthClientProvider:
    """The auth for normal connections: uses and refreshes saved tokens, never the browser."""
    return _Provider(
        url, _metadata(_NO_REDIRECT), storage, _no_browser, _no_callback, non_interactive=True
    )


async def sign_in(
    url: str,
    storage: SecretTokenStorage,
    open_browser: Callable[[str], Any],
    headers: dict[str, str] | None = None,
    timeout: float = SIGN_IN_TIMEOUT,
    cancel: threading.Event | None = None,
) -> None:
    """Runs one browser sign-in for the server at ``url`` and keeps its tokens."""
    if cancel is not None and cancel.is_set():
        raise SignInCancelled("Sign-in was cancelled.")
    multi = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=0)
    listener = multi.listeners[0]
    port = listener.extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610 - not Django
    redirect = f"http://127.0.0.1:{port}/callback"
    storage.forget_client()

    async def redirect_handler(auth_url: str) -> None:
        if cancel is not None and cancel.is_set():
            raise SignInCancelled("Sign-in was cancelled.")
        parts = urlsplit(auth_url)
        if parts.scheme != "https" and not (parts.scheme == "http" and is_loopback_url(auth_url)):
            raise SignInFailed("the server's sign-in page is not an https address")
        open_browser(auth_url)

    async def callback_handler() -> AuthorizationCodeResult:
        with anyio.fail_after(timeout):
            while True:
                if cancel is not None and cancel.is_set():
                    raise SignInCancelled("Sign-in was cancelled.")
                result = await _one_request(listener)
                if result is not None:
                    return result

    provider = _Provider(url, _metadata(redirect), storage, redirect_handler, callback_handler)

    async def _run_flow() -> None:
        http = httpx2.AsyncClient(auth=provider, headers=headers, timeout=TIMEOUT)
        async with http, Client(streamable_http_client(url, http_client=http)) as client:
            await client.list_tools()

    try:
        if cancel is None:
            await _run_flow()
        else:
            cancelled_by_user = False
            async with anyio.create_task_group() as tg:

                async def _watch_cancel() -> None:
                    nonlocal cancelled_by_user
                    while not cancel.is_set():
                        await anyio.sleep(0.05)
                    cancelled_by_user = True
                    tg.cancel_scope.cancel()

                tg.start_soon(_watch_cancel)
                await _run_flow()
                tg.cancel_scope.cancel()
            if cancelled_by_user:
                raise SignInCancelled("Sign-in was cancelled.")
    except SignInFailed:
        raise
    except Exception as exc:
        _raise_mapped(exc, timeout_msg="the sign-in was not finished within five minutes")
    finally:
        await multi.aclose()


async def verify_http(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    timeout: float = 20.0,
    cancel: threading.Event | None = None,
) -> int:
    """Verify a streamable-HTTP MCP server (API key or public) and return its tool count."""
    if cancel is not None and cancel.is_set():
        raise SignInCancelled("Connection was cancelled.")

    count = 0

    async def _probe() -> None:
        nonlocal count
        http_timeout = httpx2.Timeout(min(timeout, 15.0), read=timeout)
        http = httpx2.AsyncClient(headers=headers, timeout=http_timeout)
        with anyio.fail_after(timeout):
            async with http, Client(streamable_http_client(url, http_client=http)) as client:
                page = await client.list_tools()
                count = len(page.tools)

    try:
        if cancel is None:
            await _probe()
        else:
            cancelled_by_user = False
            async with anyio.create_task_group() as tg:

                async def _watch_cancel() -> None:
                    nonlocal cancelled_by_user
                    while not cancel.is_set():
                        await anyio.sleep(0.05)
                    cancelled_by_user = True
                    tg.cancel_scope.cancel()

                tg.start_soon(_watch_cancel)
                await _probe()
                tg.cancel_scope.cancel()
            if cancelled_by_user:
                raise SignInCancelled("Connection was cancelled.")
    except SignInFailed:
        raise
    except Exception as exc:
        _raise_mapped(exc, timeout_msg="the server did not answer in time")
    return count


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
            await _reply(
                stream,
                404,
                "Not found",
                "This address is only for signing in to SPA.",
                tone="error",
            )
            return None
        query = {k: v[0] for k, v in parse_qs(target.query).items()}
        if "error" in query:
            await _reply(stream, 200, "Sign-in refused", "You can close this tab.", tone="warn")
            detail = query.get("error_description") or query["error"]
            raise SignInFailed(f"the server refused the sign-in: {detail[:200]}")
        if not query.get("code"):
            await _reply(
                stream, 400, "Something is missing", "Try signing in again from SPA.", tone="error"
            )
            return None
        await _reply(
            stream, 200, "Signed in", "SPA is connecting. You can close this tab.", tone="ok"
        )
        return AuthorizationCodeResult(
            code=query["code"], state=query.get("state"), iss=query.get("iss")
        )


async def _reply(stream: Any, status: int, title: str, text: str, *, tone: Tone = "ok") -> None:
    body = render_oauth_page(title, text, tone=tone)
    head = (
        f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        "Cache-Control: no-store\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode()
    with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
        await stream.send(head + body)
