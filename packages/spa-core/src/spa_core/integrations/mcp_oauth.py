"""Signing in to remote MCP servers (OAuth, ADR-0031, ADR-0068, ADR-0078).

Only the user starts a sign-in, and there are three kinds: one-click, where the server registers
SPA as a client; the user's own app, with their client ID and secret; and a service account,
which needs no browser. For a browser sign-in SPA listens on one fixed port of this computer for
the redirect back and waits up to five minutes. Tokens and client registrations go to the secret
store, never to config.json.

A connection then uses ``connect_auth``: it renews a sign-in before it ends, once at a time, and
it never registers, opens a browser or sends a tool call twice. A client secret, a sign-in code
or a refresh token goes only to the sign-in server saved for that server, at the token address in
that sign-in server's own published data. Nothing the sign-in server writes back is passed on to
errors or logs.

When a sign-in is missing or can no longer be renewed, the error is ``SignInNeeded``: SPA never
opens a browser on its own.
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from secrets import compare_digest, token_urlsafe
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.auth import (
    OAuthClientProvider,
    OAuthFlowError,
    OAuthTokenError,
    PKCEParameters,
)
from mcp.client.auth import (
    OAuthRegistrationError as OAuthRegistrationError,
)
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_oauth_metadata_request,
    extract_field_from_www_auth,
    extract_resource_metadata_from_www_auth,
    handle_auth_metadata_response,
    issuers_match,
    validate_authorization_response_iss,
)
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url
from mcp_types import LATEST_PROTOCOL_VERSION
from pydantic import ValidationError

from spa_core.config.mcp import CALLBACK_PORT, OWN_CLIENT_AUTH, REDIRECT_HOSTS, McpServerSettings
from spa_core.shared.oauth_page import Tone, render_oauth_page
from spa_core.shared.urls import is_loopback_url, url_host
from spa_core.storage.secrets import SecretStore, SecretsUnavailable

SIGN_IN_TIMEOUT = 300.0  # seconds the user has to finish signing in
MAX_REQUEST = 8192  # bytes of the browser's redirect request SPA reads
RENEW_EARLY = 60.0  # a sign-in this close to its end is renewed before it is used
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
# A sign-in server answers quickly or not at all; a renewal holds up the call that needs it.
SIGN_IN_SERVER_TIMEOUT = httpx2.Timeout(15.0)
_SIGN_IN = "sign in from Settings > MCP servers"
# A permission name SPA repeats in a message; anything else a server writes there is left out.
_SCOPE_NAME = re.compile(r"[A-Za-z0-9._:/+=-]{1,200}")
_ERROR_CODE = re.compile(r"[a-z_]{1,40}")


class SignInNeeded(Exception):
    """The server wants the user to sign in, from Settings > MCP servers."""


class KeyRefused(Exception):
    """A server that takes a key turned a call down (401). Nothing can renew a key."""


class SignInFailed(Exception):
    """The sign-in did not finish: refused, timed out or the server answered wrongly."""


class SignInCancelled(SignInFailed):
    """The user cancelled the sign-in before it finished."""


class SignInUnreachable(SignInFailed):
    """The sign-in server did not answer; the sign-in itself may be fine."""


class MoreScopesNeeded(SignInFailed):
    """The server wants a permission the user has not given this server."""


def more_scopes_message(asked: str) -> str:
    """What to tell the user when a server asks for more than the settings allow."""
    named = " ".join(name for name in asked.split() if _SCOPE_NAME.fullmatch(name))[:300]
    return (
        f"the server asks for more permission{f': {named}' if named else ''}. "
        "Add it to this server's permissions in Settings, then sign in again."
    )


def app_secret_key(server_id: str) -> str:
    """Where the client secret of the user's own app for a server is kept."""
    return f"mcp/{server_id}/app/secret"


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
        self._server_id = server_id
        self._prefix = f"mcp/{server_id}/oauth/" + (f"{identity}/" if identity else "")

    async def get_tokens(self) -> OAuthToken | None:
        raw = self.saved()
        return OAuthToken.model_validate_json(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        for key, value in self._token_values(tokens).items():
            if value is None:
                self._secrets.delete(key)
            else:
                self._secrets.set(key, value)

    def _token_values(self, tokens: OAuthToken) -> dict[str, str | None]:
        ends = None
        if tokens.expires_in is not None and tokens.expires_in > 0:
            ends = str(time.time() + tokens.expires_in)
        return {
            self._prefix + "tokens": tokens.model_dump_json(),
            self._prefix + "expires_at": ends,
            self._prefix + "ended": None,
        }

    def note_ended(self, tokens: str | None) -> None:
        """Marks this sign-in as refused, unless another has replaced ``tokens``. The old
        token may still list a server's tools, so it must not read as signed in."""
        if tokens is not None:
            with contextlib.suppress(SecretsUnavailable, OSError):
                self._secrets.replace_if(
                    {self._prefix + "tokens": tokens}, {self._prefix + "ended": "yes"}
                )

    def ended(self) -> bool:
        return self._secrets.get(self._prefix + "ended") is not None

    def saved(self) -> str | None:
        """The stored tokens as they are, to tell later whether they are still the same."""
        return self._secrets.get(self._prefix + "tokens")

    def generation(self) -> str | None:
        """Changes with every new sign-in, sign-out and changed credential of this server."""
        return self._secrets.get(f"mcp-poll/{self._server_id}")

    def replace_tokens(self, before: str, generation: str | None, tokens: OAuthToken) -> bool:
        """Keeps renewed tokens only while the sign-in they renewed is still the one saved."""
        unchanged = {
            f"mcp-poll/{self._server_id}": generation,
            self._prefix + "tokens": before,
        }
        return self._secrets.replace_if(unchanged, self._token_values(tokens))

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

    def app_secret(self) -> str:
        return self._secrets.get(app_secret_key(self._server_id)) or ""

    def metadata_address(self) -> str | None:
        """Where the server last said its sign-in information is."""
        return self._secrets.get(self._prefix + "resource_metadata")

    def note_metadata_address(self, address: str | None) -> None:
        before = self.saved()
        if before is not None and address:
            with contextlib.suppress(SecretsUnavailable):
                self._secrets.replace_if(
                    {self._prefix + "tokens": before},
                    {self._prefix + "resource_metadata": address},
                )

    def signed_in(self) -> bool:
        return self.saved() is not None

    def forget_client(self) -> None:
        """A one-click sign-in registers again: the old registration may name another address."""
        self._secrets.delete(self._prefix + "client")

    def sign_out(self) -> None:
        self._secrets.delete_prefix(self._prefix)


# ---- finding the sign-in server ----------------------------------------------------------


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _same_site(url: httpx2.URL, other: httpx2.URL) -> bool:
    """The same origin, or its https form on the usual ports: where a redirect may lead."""
    if (url.scheme, url.host, url.port) == (other.scheme, other.host, other.port):
        return True
    upgraded = (url.scheme, other.scheme) == ("http", "https")
    return upgraded and url.host == other.host and url.port is None and other.port is None


def _secure(address: str, url: str) -> bool:
    """https, or plain http between programs on this computer."""
    scheme = urlsplit(address).scheme
    if scheme == "https":
        return True
    return scheme == "http" and is_loopback_url(address) and is_loopback_url(url)


@dataclass(frozen=True)
class SignInServer:
    """The sign-in server of the MCP server at ``url``, as both publish it now."""

    url: str
    issuer: str
    metadata: OAuthMetadata | None  # None: a server older than published sign-in information
    resource: ProtectedResourceMetadata | None

    def token_endpoint(self) -> str:
        if self.metadata is not None and self.metadata.token_endpoint:
            address = str(self.metadata.token_endpoint)
        else:
            address = urljoin(_origin(self.url), "/token")
        if not _secure(address, self.url):
            raise SignInFailed("the sign-in server's token address is not an https address")
        return address

    def resource_param(self) -> dict[str, str]:
        """Which server a token is for (RFC 8707), when the server publishes it."""
        if self.resource is None:
            return {}
        named = self.resource.resource
        return {"resource": str(named) if named else resource_url_from_server_url(self.url)}


async def _get(client: httpx2.AsyncClient, address: str) -> httpx2.Response:
    """Reads published sign-in information, following redirects within one site only."""
    try:
        response = await client.send(create_oauth_metadata_request(address))
        for _ in range(2):
            target = response.headers.get("location")
            if response.status_code not in (301, 302, 307, 308) or not target:
                break
            moved = urljoin(address, target)
            if _origin(moved) != _origin(address):
                break
            address = moved
            response = await client.send(create_oauth_metadata_request(address))
        return response
    except httpx2.HTTPError:
        raise SignInUnreachable("the sign-in server could not be reached") from None


async def _metadata_address(client: httpx2.AsyncClient, url: str) -> str | None:
    """The sign-in information address the server names when asked without a sign-in."""
    hello = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": LATEST_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "SPA", "version": "1"},
        },
    }
    accept = {"Accept": "application/json, text/event-stream"}
    asked = httpx2.URL(url)
    try:
        for _ in range(3):  # a server may answer at another address of its own
            async with client.stream("POST", asked, json=hello, headers=accept) as response:
                moved = response.next_request
                if response.status_code not in (307, 308) or moved is None:
                    return extract_resource_metadata_from_www_auth(response)
                if not _same_site(httpx2.URL(url), moved.url):
                    return None
                asked = moved.url
    except httpx2.HTTPError:
        pass  # reading the information itself says what is wrong
    return None


async def _published_resource(
    client: httpx2.AsyncClient, url: str, hint: str | None
) -> tuple[ProtectedResourceMetadata | None, bool]:
    """What the server publishes about its sign-in, and whether an address for it failed."""
    failed = False
    for address in build_protected_resource_metadata_discovery_urls(hint, url):
        if not _secure(address, url):
            continue
        response = await _get(client, address)
        if response.status_code >= 500 or response.status_code == 429:
            failed = True
        elif response.status_code == 200:
            try:
                return ProtectedResourceMetadata.model_validate_json(response.content), False
            except ValidationError:
                continue
    return None, failed


async def discover(
    client: httpx2.AsyncClient, url: str, *, issuer: str = "", hint: str | None = None
) -> SignInServer:
    """Where the server at ``url`` says to sign in. Sends nothing secret.

    With ``issuer``, the sign-in server saved for this server, it must still be the one named,
    and what it publishes about itself is what gets used."""
    resource, failed = await _published_resource(client, url, hint)
    origin_is_saved = bool(issuer) and issuers_match(_origin(url), issuer)
    # The server may publish it only at an address it names when asked.
    ask = resource is None and hint is None and not origin_is_saved
    if ask and (address := await _metadata_address(client, url)):
        resource, failed_there = await _published_resource(client, url, address)
        failed = failed or failed_there
    if resource is None and failed:
        # Not the same as publishing nothing: the older way must not be assumed.
        raise SignInUnreachable("the server's sign-in information is not available right now")
    named = None  # no published list: the older way, where the server's own site signs in
    if resource is not None:
        if resource.resource and not check_resource_allowed(
            requested_resource=resource_url_from_server_url(url),
            configured_resource=str(resource.resource),
        ):
            raise SignInFailed("the server's sign-in information is for another address")
        offered = [str(server) for server in resource.authorization_servers]
        named = next(
            (server for server in offered if not issuer or issuers_match(server, issuer)), None
        )
    chosen = named or _origin(url)
    if issuer and ((resource is not None and named is None) or not issuers_match(chosen, issuer)):
        raise SignInFailed(
            "the server no longer names the sign-in server saved for it. "
            "Set it up again if the change is expected."
        )
    metadata, failed = None, False
    for address in build_oauth_authorization_server_metadata_discovery_urls(named, url):
        if not _secure(address, url):
            continue
        response = await _get(client, address)
        carry_on, metadata = await handle_auth_metadata_response(response)
        # "Try later" is not publishing nothing, whatever else reads it that way.
        failed = failed or not carry_on or response.status_code == 429
        if metadata is not None:
            break
    if metadata is None and failed:
        raise SignInUnreachable("the sign-in server is not answering")
    if metadata is not None and not issuers_match(str(metadata.issuer), chosen):
        raise SignInFailed("the sign-in information names another sign-in server")
    return SignInServer(url, chosen, metadata, resource)


async def find_sign_in_server(url: str) -> dict[str, Any]:
    """What the user is shown before setting up their own app for the server at ``url``."""
    async with httpx2.AsyncClient(timeout=SIGN_IN_SERVER_TIMEOUT) as client:
        found = await discover(client, url, hint=await _metadata_address(client, url))
    if found.metadata is None:
        raise SignInFailed("this server publishes no sign-in information SPA can use")
    authorize = str(found.metadata.authorization_endpoint)
    if not _secure(authorize, url):
        raise SignInFailed("the server's sign-in page is not an https address")
    offered = (found.resource and found.resource.scopes_supported) or []
    offered = offered or found.metadata.scopes_supported or []
    return {
        "issuer": found.issuer,
        "token_host": url_host(found.token_endpoint()),
        "authorize_host": url_host(authorize),
        "scopes_offered": [name for name in offered if _SCOPE_NAME.fullmatch(name)][:100],
        "redirect_uris": [f"http://{host}:{CALLBACK_PORT}/callback" for host in REDIRECT_HOSTS],
    }


async def _saved_server(
    client: httpx2.AsyncClient, url: str, app: McpServerSettings, hint: str | None = None
) -> tuple[SignInServer, OAuthMetadata]:
    """The sign-in server saved for the user's own app, checked before anything is sent to it."""
    if not app.issuer or not app.client_id:
        raise SignInFailed(
            "no client ID and sign-in server are saved for this server; set it up again"
        )
    found = await discover(client, url, issuer=app.issuer, hint=hint)
    if found.metadata is None:
        raise SignInFailed("the sign-in server publishes no information SPA can check")
    found.token_endpoint()
    return found, found.metadata


# ---- tokens ------------------------------------------------------------------------------


def _client_method(metadata: OAuthMetadata | None, secret: str) -> str:
    if not secret:
        return "none"
    offered = (metadata and metadata.token_endpoint_auth_methods_supported) or []
    if "client_secret_post" in offered and "client_secret_basic" not in offered:
        return "client_secret_post"
    return "client_secret_basic"


def _read_token(response: httpx2.Response) -> OAuthToken:
    """The token in a sign-in server's answer. Its text is never passed on: it can repeat what
    was sent."""
    if response.status_code >= 500 or response.status_code == 429:
        raise SignInUnreachable(f"the sign-in server is not answering ({response.status_code})")
    if response.status_code not in (200, 201):
        code = ""
        with contextlib.suppress(ValueError, TypeError, KeyError):
            said = response.json()["error"]
            code = f", {said}" if _ERROR_CODE.fullmatch(said) else ""
        raise SignInFailed(f"the sign-in server refused ({response.status_code}{code})")
    try:
        return OAuthToken.model_validate_json(response.content)
    except ValidationError:
        raise SignInFailed("the sign-in server's answer could not be read") from None


async def _ask_token(
    client: httpx2.AsyncClient,
    server: SignInServer,
    data: dict[str, str],
    client_id: str,
    secret: str,
    method: str,
) -> OAuthToken:
    form = {**data, **server.resource_param(), "client_id": client_id}
    headers = {"Accept": "application/json"}
    if secret and method == "client_secret_post":
        form["client_secret"] = secret
    elif secret and method == "client_secret_basic":
        pair = f"{quote(client_id, safe='')}:{quote(secret, safe='')}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    try:
        response = await client.post(
            server.token_endpoint(), data=form, headers=headers, follow_redirects=False
        )
    except httpx2.HTTPError:
        raise SignInUnreachable("the sign-in server could not be reached") from None
    return _read_token(response)


async def _service_request(
    client: httpx2.AsyncClient,
    url: str,
    storage: SecretTokenStorage,
    app: McpServerSettings,
    hint: str | None = None,
) -> Callable[[], Awaitable[OAuthToken]]:
    """The token request of a service account, its sign-in server checked and not yet sent."""
    secret = storage.app_secret()
    if not secret:
        raise SignInFailed("add this service account's client secret in Settings, then sign in")
    server, published = await _saved_server(client, url, app, hint)
    data = {"grant_type": "client_credentials"}
    if app.scopes:
        data["scope"] = " ".join(app.scopes)
    method = _client_method(published, secret)
    return partial(_ask_token, client, server, data, app.client_id, secret, method)


# ---- connections -------------------------------------------------------------------------


@dataclass(frozen=True)
class Refusal:
    """A tool call the server turned down for its sign-in: 401, or 403 for more permission."""

    status: int
    token: str = ""  # the token the call was sent with
    scopes: str = ""

    @property
    def redirected(self) -> bool:
        return 300 <= self.status < 400


def _is_tool_call(request: httpx2.Request) -> bool:
    if request.method != "POST":
        return False
    try:
        body = json.loads(request.content)
    except ValueError:
        return False
    messages = body if isinstance(body, list) else [body]
    return any(isinstance(m, dict) and m.get("method") == "tools/call" for m in messages)


def _asked_scopes(response: httpx2.Response) -> str | None:
    """The permissions a 403 asks for, or None when it is not about permissions."""
    if response.status_code != 403:
        return None
    if extract_field_from_www_auth(response, "error") != "insufficient_scope":
        return None
    return extract_field_from_www_auth(response, "scope") or ""


class ConnectionAuth(httpx2.Auth):
    """What one connection to the server at ``url`` sends with each request.

    ``storage`` is None for a server without a sign-in; ``server`` names the user's own app.
    A tool call goes out once whatever comes back: it is never renewed for, sent again or
    redirected here, and ``refused`` says what the server answered. It goes straight to the
    address that last answered this connection, which a redirect may have moved."""

    def __init__(
        self,
        url: str,
        storage: SecretTokenStorage | None,
        server: McpServerSettings | None = None,
        *,
        lock: anyio.Lock | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = url
        self._storage = storage
        self._app = server if server is not None and server.auth in OWN_CLIENT_AUTH else None
        self.keyed = storage is None and server is not None and bool(server.header_keys)
        self._lock = lock or anyio.Lock()
        self._transport = transport
        self.refused: Refusal | None = None
        self.problem: Exception | None = None  # why another request could not be sent
        self._address: httpx2.URL | None = None  # where the server last answered

    def _tokens(self) -> OAuthToken | None:
        raw = self._storage.saved() if self._storage is not None else None
        return OAuthToken.model_validate_json(raw) if raw else None

    def _authorize(self, request: httpx2.Request) -> str:
        tokens = self._tokens()
        if tokens is None:
            return ""
        request.headers["Authorization"] = f"Bearer {tokens.access_token}"
        return tokens.access_token

    def _expiring(self) -> bool:
        tokens = self._tokens()
        ends = self._storage.get_expiry() if self._storage is not None else None
        if tokens is None or ends is None or ends - time.time() >= RENEW_EARLY:
            return False
        service = self._app is not None and self._app.auth == "service"
        return service or bool(tokens.refresh_token)

    async def ensure_fresh(self) -> None:
        """Renews a sign-in that ends within a minute, before anything is sent with it."""
        if self._expiring():
            await self.renew()

    async def renew(self, refused: str | None = None) -> None:
        """Renews the sign-in, one at a time, or raises ``SignInNeeded``.

        ``refused`` is a token the server turned down. A renewal that ends after a sign-out,
        a removal or a new sign-in writes nothing."""
        if self._storage is None:
            raise SignInNeeded(_SIGN_IN)
        async with self._lock:
            before = self._storage.saved()
            if before is None:
                raise SignInNeeded(_SIGN_IN)
            current = OAuthToken.model_validate_json(before)
            if refused is None:
                if not self._expiring():
                    return  # another has renewed it
            elif current.access_token != refused:
                return
            await self._renew_tokens(self._storage, before, current)

    async def _renew_tokens(
        self, storage: SecretTokenStorage, before: str, current: OAuthToken
    ) -> None:
        generation = storage.generation()
        hint = storage.metadata_address()
        saved = False
        try:
            async with httpx2.AsyncClient(
                timeout=SIGN_IN_SERVER_TIMEOUT, transport=self._transport
            ) as client:
                if self._app is not None and self._app.auth == "service":
                    ask = await _service_request(client, self._url, storage, self._app, hint)
                else:
                    ask = await self._refresh_request(client, storage, current, hint)
                # Only the request and the save are not interrupted: the server may replace the
                # old refresh token as soon as it has it.
                with anyio.CancelScope(shield=True):
                    tokens = await ask()
                    if tokens.refresh_token is None:
                        tokens.refresh_token = current.refresh_token
                    if tokens.scope is None:
                        tokens.scope = current.scope
                    saved = storage.replace_tokens(before, generation, tokens)
        except SignInUnreachable:
            raise
        except SignInFailed as exc:
            storage.note_ended(before)
            raise SignInNeeded(f"{_SIGN_IN}: {exc}") from None
        except SignInNeeded:
            storage.note_ended(before)
            raise
        if not saved:
            raise SignInNeeded(_SIGN_IN)

    async def _refresh_request(
        self,
        client: httpx2.AsyncClient,
        storage: SecretTokenStorage,
        current: OAuthToken,
        hint: str | None,
    ) -> Callable[[], Awaitable[OAuthToken]]:
        """The refresh request, its sign-in server checked and not yet sent."""
        if not current.refresh_token:
            raise SignInNeeded(_SIGN_IN)
        data = {"grant_type": "refresh_token", "refresh_token": current.refresh_token}
        if self._app is not None:
            server, published = await _saved_server(client, self._url, self._app, hint)
            secret = storage.app_secret()
            method = _client_method(published, secret)
            return partial(_ask_token, client, server, data, self._app.client_id, secret, method)
        info = await storage.get_client_info()
        if info is None or not info.client_id:
            raise SignInNeeded(_SIGN_IN)
        # The registration keeps to the sign-in server that issued it, when that was noted.
        server = await discover(client, self._url, issuer=info.issuer or "", hint=hint)
        if server.metadata is None and info.issuer:
            raise SignInNeeded(_SIGN_IN)
        return partial(
            _ask_token,
            client,
            server,
            data,
            info.client_id,
            info.client_secret or "",
            info.token_endpoint_auth_method or "none",
        )

    def _answered(self, request: httpx2.Request, response: httpx2.Response) -> None:
        """Keeps where a message other than a tool call was answered, after any redirect."""
        answered = request.method == "POST" and response.is_success
        if answered and _same_site(httpx2.URL(self._url), request.url):
            self._address = request.url

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        # A request the client builds to follow a redirect has not read its body yet.
        await request.aread()
        if _is_tool_call(request):
            if self._address is not None:
                request.url = self._address
            token = self._authorize(request)
            response = yield request
            response.next_request = None  # not followed: the call goes out once
            if response.has_redirect_location:
                self.refused = Refusal(response.status_code)
            elif self._storage is not None or self.keyed:
                if response.status_code == 401:
                    self.refused = Refusal(401, token=token)
                elif self._storage is not None and (asked := _asked_scopes(response)) is not None:
                    self.refused = Refusal(403, token=token, scopes=asked)
            return
        if self._storage is None:
            response = yield request
            self._answered(request, response)
            return
        try:
            await self.ensure_fresh()
            token = self._authorize(request)
            response = yield request
            if response.status_code == 401:
                _keep_address(
                    self._storage, self._url, extract_resource_metadata_from_www_auth(response)
                )
                await self.renew(refused=token)
                self._authorize(request)
                response = yield request
                if response.status_code == 401:
                    self._storage.note_ended(self._storage.saved())
                    raise SignInNeeded(_SIGN_IN)
            if (asked := _asked_scopes(response)) is not None:
                raise MoreScopesNeeded(more_scopes_message(asked))
            self._answered(request, response)
        except (SignInNeeded, SignInFailed) as exc:
            self.problem = exc
            raise


def connect_auth(
    url: str,
    storage: SecretTokenStorage | None,
    server: McpServerSettings | None = None,
    *,
    lock: anyio.Lock | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> ConnectionAuth:
    """The auth for normal connections: uses and renews saved tokens, never the browser."""
    return ConnectionAuth(url, storage, server, lock=lock, transport=transport)


# ---- signing in --------------------------------------------------------------------------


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
    """The SDK's sign-in for one-click servers, which register SPA as a client. SPA asks to be a
    public client; a server that only gives out clients with a secret gets asked for one of those,
    and the secret it issues stays in the secret store with the tokens (ADR-0068). The page and
    icon are only for show, so a server that refuses them gets asked once more without them.

    The permissions asked for never grow: the user's list is sent when there is one, and a server
    that wants more afterwards ends the sign-in (ADR-0078)."""

    def __init__(self, *args: Any, scopes: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._scopes = scopes
        self.problem: SignInFailed | None = None
        self.metadata_address: str | None = None  # as the server named it in a 401

    async def _perform_authorization_code_grant(self) -> tuple[str, str]:
        if self._scopes:
            self.context.client_metadata.scope = self._scopes
        return await super()._perform_authorization_code_grant()

    async def _handle_token_response(self, response: httpx2.Response) -> None:
        await response.aread()
        token = _read_token(response)
        if token.scope is None:
            token.scope = self.context.client_metadata.scope
        self.context.current_tokens = token
        self.context.update_token_expiry(token)
        await self.context.storage.set_tokens(token)

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        flow = super().async_auth_flow(request)
        try:
            outgoing = await anext(flow)
            while True:
                sent = self._as_offered(outgoing)
                response = yield sent
                if sent.url == request.url and response.status_code == 401:
                    self.metadata_address = extract_resource_metadata_from_www_auth(response)
                if sent.url == request.url and (asked := _asked_scopes(response)) is not None:
                    self.problem = MoreScopesNeeded(more_scopes_message(asked))
                    raise self.problem
                if response.status_code in (400, 422) and self._registers(sent):
                    body = json.loads(sent.content)
                    plain = {k: v for k, v in body.items() if k not in _LOOKS}
                    if plain != body:
                        response = yield httpx2.Request("POST", sent.url, json=plain)
                outgoing = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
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


async def _listen() -> Any:
    """The one port every browser sign-in comes back to, on this computer only."""
    try:
        return await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=CALLBACK_PORT)
    except OSError:
        raise SignInFailed(
            f"Port {CALLBACK_PORT} on this computer is in use, so the sign-in could not come back. "
            "Finish or cancel another sign-in, or close what uses the port, then try again."
        ) from None


async def _list_once(
    url: str, auth: ConnectionAuth | _Provider, headers: dict[str, str] | None
) -> None:
    """Asks the server for its tools, which shows that it accepts the sign-in."""
    try:
        http = httpx2.AsyncClient(auth=auth, headers=headers, timeout=TIMEOUT)
        async with http, Client(streamable_http_client(url, http_client=http)) as client:
            await client.list_tools()
    except Exception:
        # The transport reports only that the connection closed; the auth knows why.
        if isinstance(auth.problem, SignInNeeded):
            raise SignInFailed("the server did not accept the sign-in") from None
        if auth.problem is not None:
            raise auth.problem from None
        raise


def _keep_address(storage: SecretTokenStorage, url: str, address: str | None) -> None:
    """Keeps where the server said its sign-in information is, for renewals."""
    if address and _secure(address, url):
        storage.note_metadata_address(address)


async def sign_in(
    url: str,
    storage: SecretTokenStorage,
    open_browser: Callable[[str], Any],
    headers: dict[str, str] | None = None,
    timeout: float = SIGN_IN_TIMEOUT,
    cancel: threading.Event | None = None,
    server: McpServerSettings | None = None,
) -> None:
    """Runs one sign-in for the server at ``url`` and keeps its tokens. ``server`` says how:
    with the user's own app, as a service account, or (the default) in one click."""
    if cancel is not None and cancel.is_set():
        raise SignInCancelled("Sign-in was cancelled.")
    app = server if server is not None and server.auth in OWN_CLIENT_AUTH else None
    service = app is not None and app.auth == "service"
    multi: Any = None if service else await _listen()  # no browser for a service account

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
                result = await _one_request(multi.listeners[0])
                if result is not None:
                    return result

    def redirect_uri() -> str:
        port = multi.listeners[0].extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610
        return f"http://{app.redirect_host if app else '127.0.0.1'}:{port}/callback"

    async def _one_click() -> None:
        storage.forget_client()
        provider = _Provider(
            url,
            _metadata(redirect_uri()),
            storage,
            redirect_handler,
            callback_handler,
            scopes=" ".join(server.scopes) if server is not None else "",
        )
        await _list_once(url, provider, headers)
        _keep_address(storage, url, provider.metadata_address)

    async def _with_own_client(app: McpServerSettings) -> None:
        async with httpx2.AsyncClient(timeout=SIGN_IN_SERVER_TIMEOUT) as client:
            hint = await _metadata_address(client, url) if app.issuer else None
            if app.auth == "service":
                tokens = await (await _service_request(client, url, storage, app, hint))()
            else:
                tokens = await _authorized(client, app, hint)
        if tokens.scope is None:
            tokens.scope = " ".join(app.scopes) or None
        await storage.set_tokens(tokens)
        _keep_address(storage, url, hint)
        await _list_once(url, connect_auth(url, storage, app), headers)

    async def _authorized(
        client: httpx2.AsyncClient, app: McpServerSettings, hint: str | None
    ) -> OAuthToken:
        """The browser step with the user's own client: nothing is registered."""
        found, published = await _saved_server(client, url, app, hint)
        redirect, state, proof = redirect_uri(), token_urlsafe(32), PKCEParameters.generate()
        query = {
            "response_type": "code",
            "client_id": app.client_id,
            "redirect_uri": redirect,
            "state": state,
            "code_challenge": proof.code_challenge,
            "code_challenge_method": "S256",
            **found.resource_param(),
        }
        if app.scopes:
            query["scope"] = " ".join(app.scopes)
            if "offline_access" in app.scopes:
                query["prompt"] = "consent"
        endpoint = str(published.authorization_endpoint)
        await redirect_handler(f"{endpoint}{'&' if '?' in endpoint else '?'}{urlencode(query)}")
        answer = await callback_handler()
        if answer.state is None or not compare_digest(answer.state, state):
            raise SignInFailed("the answer did not belong to this sign-in")
        try:
            validate_authorization_response_iss(answer.iss, published)
        except OAuthFlowError:
            raise SignInFailed("the answer named another sign-in server (iss)") from None
        secret = storage.app_secret()
        data = {
            "grant_type": "authorization_code",
            "code": answer.code,
            "redirect_uri": redirect,
            "code_verifier": proof.code_verifier,
        }
        method = _client_method(published, secret)
        return await _ask_token(client, found, data, app.client_id, secret, method)

    async def _run_flow() -> None:
        if app is None:
            await _one_click()
        else:
            await _with_own_client(app)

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
        if multi is not None:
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
