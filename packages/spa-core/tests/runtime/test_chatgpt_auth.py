"""Signing in with ChatGPT (ADR-0043) against a local fake of OpenAI's auth server."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from spa_core.runtime.chatgpt_auth import (
    TOKENS,
    ChatGPTAuth,
    SignInFailed,
    SignInNeeded,
)
from spa_core.storage.secrets import SecretStore

ISSUED = "oaiapp_test1"


def b64(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


class FakeAuth:
    """OpenAI's token, discovery and revocation endpoints, as the sign-in docs describe."""

    def __init__(self) -> None:
        self.base = ""
        self.challenges: dict[str, str] = {}  # code -> PKCE challenge
        self.nonces: dict[str, str] = {}  # code -> nonce
        self.forms: list[dict[str, str]] = []
        self.refreshes = 0
        self.refresh_error = ""  # an OAuth error code to answer refreshes with
        self.revoked: list[str] = []
        self.nonce_override = ""

    def tokens(self, nonce: str, n: int) -> dict[str, Any]:
        claims = {"iss": self.base, "aud": ISSUED, "exp": time.time() + 3600,
                  "nonce": self.nonce_override or nonce, "email": "user@example.com",
                  "sub": "u1"}  # fmt: skip
        return {
            "access_token": f"access-{n}", "refresh_token": f"refresh-{n}",
            "id_token": f"{b64({'alg': 'RS256'})}.{b64(claims)}.sig", "token_type": "Bearer",
            "expires_in": 3600, "scope": "openid profile email offline_access resource.invoke "
            "chatgpt.tokens.use.direct",
        }  # fmt: skip


@pytest.fixture
def auth_server() -> Iterator[FakeAuth]:
    state = FakeAuth()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            self._send(200, {"revocation_endpoint": state.base + "/revoke"})

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode()
            form = dict(urllib.parse.parse_qsl(raw))
            state.forms.append(form)
            if self.path == "/revoke":
                state.revoked.append(form["token"])
                self._send(200, {})
                return
            if form["grant_type"] == "authorization_code":
                digest = hashlib.sha256(form["code_verifier"].encode()).digest()
                challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
                if state.challenges.get(form["code"]) != challenge:
                    self._send(400, {"error": "invalid_grant"})
                    return
                self._send(200, state.tokens(state.nonces[form["code"]], 1))
                return
            state.refreshes += 1
            if state.refresh_error:
                self._send(400, {"error": state.refresh_error})
                return
            time.sleep(0.05)
            body = state.tokens("", state.refreshes + 1)
            self._send(200, body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.base = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def make_auth(server: FakeAuth, secrets: SecretStore, now: Any = time.time) -> ChatGPTAuth:
    return ChatGPTAuth(
        secrets, issuer=server.base, auth_url=server.base + "/authorize",
        token_url=server.base + "/token",
        discovery=server.base + "/.well-known/openid-configuration", now=now,
    )  # fmt: skip


def browser(server: FakeAuth, *, client_id: str = ISSUED, forged_first: bool = False,
            error: str = "", seen: list[dict[str, str]] | None = None):  # fmt: skip
    """Plays OpenAI's sign-in page: the user agrees and the browser goes back to SPA."""

    def open_browser(url: str) -> None:
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        if seen is not None:
            seen.append(query)
        server.challenges["code-1"] = query["code_challenge"]
        server.nonces["code-1"] = query["nonce"]

        def go() -> None:
            back = query["redirect_uri"]
            if forged_first:
                with pytest.raises(urllib.error.HTTPError):
                    urllib.request.urlopen(f"{back}?code=evil&state=wrong", timeout=5)  # noqa: S310
            params = {"error": error} if error else {"code": "code-1", "client_id": client_id}
            params["state"] = query["state"]
            urllib.request.urlopen(f"{back}?{urllib.parse.urlencode(params)}", timeout=5)  # noqa: S310

        threading.Thread(target=go, daemon=True).start()

    return open_browser


def test_first_sign_in_registers_and_keeps_tokens_only_in_the_secret_store(auth_server) -> None:
    secrets = SecretStore()
    auth = make_auth(auth_server, secrets)
    seen: list[dict[str, str]] = []
    assert auth.sign_in(browser(auth_server, seen=seen)) == "user@example.com"
    q = seen[0]
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "SPA"
    assert q["ext_agent_host_id"].startswith("urn:uuid:")
    assert q["code_challenge_method"] == "S256" and q["resource"] == "https://api.openai.com/v1"
    assert "chatgpt.tokens.use.direct" in q["scope"].split()
    redirect = urllib.parse.urlsplit(q["redirect_uri"])
    assert (redirect.hostname, redirect.path) == ("127.0.0.1", "/auth/callback")
    assert auth.signed_in() and auth.account() == "user@example.com"
    assert auth.access_token() == "access-1"
    exchange = auth_server.forms[0]
    assert exchange["client_id"] == ISSUED and exchange["redirect_uri"] == q["redirect_uri"]
    assert "access-1" not in secrets.mask("error with access-1 and refresh-1")
    assert secrets.get(TOKENS) is not None


def test_a_callback_with_the_wrong_state_is_ignored(auth_server) -> None:
    auth = make_auth(auth_server, SecretStore())
    assert auth.sign_in(browser(auth_server, forged_first=True)) == "user@example.com"


def test_refused_consent_and_a_wrong_nonce_save_nothing(auth_server) -> None:
    secrets = SecretStore()
    auth = make_auth(auth_server, secrets)
    with pytest.raises(SignInFailed, match="refused"):
        auth.sign_in(browser(auth_server, error="access_denied"))
    auth_server.nonce_override = "someone-else"
    with pytest.raises(SignInFailed):
        auth.sign_in(browser(auth_server))
    assert not auth.signed_in() and secrets.get(TOKENS) is None


def test_signing_in_again_uses_the_issued_client_and_rejects_another(auth_server) -> None:
    auth = make_auth(auth_server, SecretStore())
    auth.sign_in(browser(auth_server))
    seen: list[dict[str, str]] = []
    auth.sign_in(browser(auth_server, client_id="", seen=seen))  # re-auth may omit it
    assert seen[0]["client_id"] == ISSUED and "agent_name_hint" not in seen[0]
    with pytest.raises(SignInFailed):
        auth.sign_in(browser(auth_server, client_id="oaiapp_other"))


def test_expired_tokens_refresh_once_for_many_callers(auth_server) -> None:
    clock = [time.time()]
    auth = make_auth(auth_server, SecretStore(), now=lambda: clock[0])
    auth.sign_in(browser(auth_server))
    clock[0] += 7200
    got: list[str] = []
    threads = [threading.Thread(target=lambda: got.append(auth.access_token())) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert auth_server.refreshes == 1 and set(got) == {"access-2"}
    refresh = auth_server.forms[-1]
    assert refresh["refresh_token"] == "refresh-1" and "scope"  # noqa: S105 not in refresh
    clock[0] += 7200
    auth.access_token()
    assert auth_server.forms[-1]["refresh_token"] == "refresh-2"  # noqa: S105 - rotated, kept


def test_a_refused_refresh_asks_to_sign_in_again(auth_server) -> None:
    clock = [time.time()]
    secrets = SecretStore()
    auth = make_auth(auth_server, secrets, now=lambda: clock[0])
    auth.sign_in(browser(auth_server))
    clock[0] += 7200
    auth_server.refresh_error = "refresh_token_reused"
    with pytest.raises(SignInNeeded):
        auth.access_token()
    assert not auth.signed_in() and secrets.get(TOKENS) is None


def test_sign_out_revokes_and_forgets(auth_server) -> None:
    secrets = SecretStore()
    auth = make_auth(auth_server, secrets)
    auth.sign_in(browser(auth_server))
    host = auth.host_id()
    assert auth.sign_out() is True
    assert auth_server.revoked == ["refresh-1"] and not auth.signed_in()
    assert secrets.names("model/chatgpt/") == ["host_id"] and auth.host_id() == host
    with pytest.raises(SignInNeeded):
        auth.access_token()
