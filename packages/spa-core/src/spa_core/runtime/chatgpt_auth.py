"""Signing in with ChatGPT to use the user's plan (ADR-0043 §8).

The flow OpenAI documents for open-source apps: OAuth 2.0 with PKCE, state and nonce, a
redirect to ``http://127.0.0.1:<port>/auth/callback``, and self-serve registration
(``dynamic_agent_client``) whose issued client ID comes back on the first callback. Only the
user starts a sign-in; SPA never opens a browser on its own.

Tokens, the issued client ID and the per-install host ID live in the secret store under
``model/chatgpt/``, never in config.json. The ID token comes straight from OpenAI's token
endpoint over TLS, so its claims are checked (issuer, audience, expiry, nonce) without a
signature check, as OpenID Connect allows; it is used only for the e-mail shown in Settings.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import secrets as random
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from spa_model import BackendError

from spa_core.shared.oauth_page import Tone, render_oauth_page
from spa_core.shared.urls import is_loopback_url
from spa_core.storage.secrets import SecretStore

ISSUER = "https://auth.openai.com"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
NEW_CLIENT = "dynamic_agent_client"
APP_NAME = "SPA"
USAGE_PAGE = "https://chatgpt.com/settings/usage"

KEY = "model/chatgpt/"
TOKENS = KEY + "oauth/tokens"  # the store masks every token under …/oauth/tokens
CLIENT = KEY + "client"
HOST = KEY + "host_id"

SIGN_IN_TIMEOUT = 300.0
REFRESH_EARLY = 120.0  # seconds before expiry when SPA refreshes
MAX_REQUEST = 8192
# Refresh errors after which only a new sign-in helps (OpenAI's errors page).
TERMINAL = frozenset({
    "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
    "refresh_token_invalidated", "refresh_token_reused",
})  # fmt: skip


class SignInNeeded(BackendError):
    """No usable sign-in: the user signs in again in Settings > Model."""


class SignInFailed(Exception):
    """The sign-in did not finish: refused, timed out or answered wrongly."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class ChatGPTAuth:
    def __init__(
        self,
        store: SecretStore,
        *,
        issuer: str = ISSUER,
        auth_url: str = AUTHORIZE,
        token_url: str = TOKEN,
        discovery: str = DISCOVERY,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._issuer = issuer
        self._auth_url = auth_url
        self._token_url = token_url
        self._discovery = discovery
        self._now = now
        self._lock = threading.Lock()  # one refresh at a time; the token rotates
        self._opener = urllib.request.build_opener(_NoRedirect())

    # ---- state ----------------------------------------------------------------------------
    def host_id(self) -> str:
        """The per-install ID OpenAI asks for, saved before the first sign-in."""
        host = self._store.get(HOST)
        if not host:
            host = f"urn:uuid:{uuid.uuid4()}"
            self._store.set(HOST, host)
        return host

    def _tokens(self) -> dict[str, Any] | None:
        raw = self._store.get(TOKENS)
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def signed_in(self) -> bool:
        return self._tokens() is not None

    def account(self) -> str:
        return str((self._tokens() or {}).get("email") or "")

    # ---- signing in -----------------------------------------------------------------------
    def sign_in(self, open_browser: Callable[[str], Any], timeout: float = SIGN_IN_TIMEOUT) -> str:
        """One browser sign-in; returns the account's e-mail."""
        client = self._store.get(CLIENT) or ""
        verifier = random.token_urlsafe(64)
        challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
        state, nonce = random.token_urlsafe(24), random.token_urlsafe(24)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(8)
            redirect = f"http://127.0.0.1:{listener.getsockname()[1]}/auth/callback"
            params = {
                "client_id": client or NEW_CLIENT, "response_type": "code",
                "redirect_uri": redirect, "scope": SCOPE, "resource": RESOURCE,
                "state": state, "nonce": nonce, "code_challenge": challenge,
                "code_challenge_method": "S256", "ext_agent_host_id": self.host_id(),
            }  # fmt: skip
            if not client:
                params["agent_name_hint"] = APP_NAME
            open_browser(f"{self._auth_url}?{urlencode(params, quote_via=quote)}")
            query = _wait_for_callback(listener, state, timeout)
        issued = query.get("client_id", "")
        if client and issued and issued != client:
            raise SignInFailed("ChatGPT answered for another registration of SPA.")
        if not client and (not issued or issued == NEW_CLIENT):
            raise SignInFailed("ChatGPT did not finish registering SPA. Try again.")
        client_id = client or issued
        body = self._post(self._token_url, {
            "grant_type": "authorization_code", "client_id": client_id, "code": query["code"],
            "code_verifier": verifier, "redirect_uri": redirect, "resource": RESOURCE,
        }, failure=SignInFailed)  # fmt: skip
        claims = self._check_id_token(str(body.get("id_token") or ""), client_id, nonce)
        if PLAN_SCOPE not in str(body.get("scope") or "").split():
            raise SignInFailed("ChatGPT did not allow SPA to use your plan.")
        self._store.set(CLIENT, client_id)
        self._save(body, claims)
        return str(claims.get("email") or "")

    def _check_id_token(self, token: str, client_id: str, nonce: str) -> dict[str, Any]:
        try:
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        except (IndexError, ValueError) as exc:
            raise SignInFailed("ChatGPT's answer had no readable identity.") from exc
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if (
            claims.get("iss") != self._issuer
            or client_id not in audiences
            or float(claims.get("exp") or 0) < self._now() - 60
            or claims.get("nonce") != nonce
        ):
            raise SignInFailed("ChatGPT's answer did not match this sign-in.")
        return claims

    def _save(self, body: dict[str, Any], claims: dict[str, Any] | None = None) -> None:
        old = self._tokens() or {}
        access = body.get("access_token")
        if not isinstance(access, str) or not access:
            raise SignInFailed("ChatGPT did not return a token.")
        self._store.set(TOKENS, json.dumps({
            "access_token": access,
            "refresh_token": body.get("refresh_token") or old.get("refresh_token") or "",
            "id_token": body.get("id_token") or old.get("id_token") or "",
            "expires_at": self._now() + float(body.get("expires_in") or 3600),
            "email": (claims or {}).get("email") or old.get("email") or "",
            "subject": (claims or {}).get("sub") or old.get("subject") or "",
        }))  # fmt: skip

    # ---- using the plan -------------------------------------------------------------------
    def access_token(self) -> str:
        """A token that is valid now, refreshed once for every caller when it is about to
        expire. ``SignInNeeded`` when the user has to sign in again."""
        with self._lock:
            tokens = self._tokens()
            if tokens is None:
                raise SignInNeeded("Sign in with ChatGPT in Settings > Model first.")
            if float(tokens.get("expires_at") or 0) - REFRESH_EARLY > self._now():
                return str(tokens["access_token"])
            client = self._store.get(CLIENT) or ""
            try:
                body = self._post(self._token_url, {
                    "grant_type": "refresh_token", "client_id": client,
                    "refresh_token": str(tokens.get("refresh_token") or ""), "resource": RESOURCE,
                }, failure=BackendError)  # fmt: skip
            except _Refused as exc:
                if exc.code in TERMINAL:
                    self._store.delete(TOKENS)
                    raise SignInNeeded(
                        "The ChatGPT sign-in has ended. Sign in again in Settings > Model."
                    ) from exc
                raise BackendError(f"ChatGPT did not renew the sign-in ({exc.code}).") from exc
            self._save(body)
            return str(body["access_token"])

    def sign_out(self) -> bool:
        """Revoke the refresh token and forget the sign-in. True if OpenAI confirmed it."""
        tokens = self._tokens() or {}
        client = self._store.get(CLIENT) or ""
        confirmed = False
        if tokens.get("refresh_token") and client:
            try:
                endpoint = str(self._get(self._discovery).get("revocation_endpoint") or "")
                if endpoint.startswith("https://") or is_loopback_url(endpoint):
                    self._post(endpoint, {
                        "token": str(tokens["refresh_token"]),
                        "token_type_hint": "refresh_token", "client_id": client,
                    }, failure=BackendError)  # fmt: skip
                    confirmed = True
            except (BackendError, _Refused):
                confirmed = False
        with self._lock:
            self._store.delete(TOKENS)
            self._store.delete(CLIENT)  # a client is bound to the account it registered
        return confirmed

    # ---- HTTP -----------------------------------------------------------------------------
    def _post(self, url: str, form: dict[str, str], failure: type[Exception]) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - fixed https endpoints (tests: loopback)
            url, data=urlencode(form).encode("ascii"), method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "Accept": "application/json"},
        )  # fmt: skip
        return self._send(request, failure)

    def _get(self, url: str) -> dict[str, Any]:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})  # noqa: S310
        return self._send(request, BackendError)

    def _send(self, request: urllib.request.Request, failure: type[Exception]) -> dict[str, Any]:
        try:
            with self._opener.open(request, timeout=30) as resp:
                raw = resp.read().decode("utf-8") or "{}"
        except urllib.error.HTTPError as exc:
            code = _error_code(exc.read().decode("utf-8", errors="replace"))
            if failure is SignInFailed:
                raise SignInFailed(f"ChatGPT refused the sign-in ({code or exc.code}).") from exc
            raise _Refused(code or str(exc.code)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise failure(f"Cannot reach ChatGPT's sign-in service: {exc}") from exc
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise failure("ChatGPT's sign-in service sent a broken answer.") from exc
        return body if isinstance(body, dict) else {}


class _Refused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _error_code(raw: str) -> str:
    try:
        body = json.loads(raw)
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "")
    return str(error or "")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _wait_for_callback(listener: socket.socket, state: str, timeout: float) -> dict[str, str]:
    """The browser's redirect back: its query, once ``state`` matches. Other requests to the
    port (a forged state, a favicon) are answered and ignored."""
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise SignInFailed("The sign-in was not finished within five minutes.")
        listener.settimeout(left)
        try:
            conn, _ = listener.accept()
        except TimeoutError:
            continue
        with conn:
            conn.settimeout(10)
            data = b""
            try:
                while b"\r\n\r\n" not in data and len(data) < MAX_REQUEST:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except OSError:
                continue
            parts = data.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
            target = urlsplit(parts[1]) if len(parts) == 3 and parts[0] == "GET" else None
            if target is None or target.path != "/auth/callback":
                _reply(
                    conn,
                    404,
                    "Not found",
                    "This address is only for signing in to SPA.",
                    tone="error",
                )
                continue
            query = dict(parse_qsl(target.query))
            if query.get("state") != state:
                _reply(
                    conn, 400, "Not this sign-in", "Start signing in again from SPA.", tone="error"
                )
                continue
            if "error" in query:
                _reply(conn, 200, "Sign-in refused", "You can close this tab.", tone="warn")
                raise SignInFailed("You refused the sign-in, so SPA cannot use your plan.")
            if not query.get("code"):
                _reply(
                    conn,
                    400,
                    "Something is missing",
                    "Try signing in again from SPA.",
                    tone="error",
                )
                continue
            _reply(
                conn,
                200,
                "Signed in",
                "SPA can use your ChatGPT plan. You can close this tab.",
                tone="ok",
            )
            return query


def _reply(conn: socket.socket, status: int, title: str, text: str, *, tone: Tone = "ok") -> None:
    body = render_oauth_page(title, text, tone=tone)
    head = (
        f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        "Cache-Control: no-store\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode()
    with contextlib.suppress(OSError):
        conn.sendall(head + body)
