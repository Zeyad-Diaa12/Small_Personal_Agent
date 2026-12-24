"""SPA's name, page and icon on a server's consent page (ADR-0068). Offline: no real server."""

from __future__ import annotations

import json
from typing import Any

import anyio
import httpx2
import pytest
from spa_core.integrations import mcp_oauth
from spa_core.storage.secrets import SecretStore

BASE = "https://mcp.example.test"


class _ReachedConsent(Exception):
    pass


def _registrations(refuse: set[str], status: int = 400, secret_only: bool = False) -> list[dict]:
    """Run a sign-in up to the consent page and return every registration SPA sent."""
    seen: list[dict[str, Any]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.startswith("/.well-known/oauth-protected-resource"):
            return httpx2.Response(
                200, json={"resource": f"{BASE}/mcp", "authorization_servers": [BASE]}
            )
        if path.startswith("/.well-known/"):
            methods = ["client_secret_post"] if secret_only else ["none"]
            return httpx2.Response(
                200,
                json={
                    "issuer": BASE,
                    "authorization_endpoint": f"{BASE}/authorize",
                    "token_endpoint": f"{BASE}/token",
                    "registration_endpoint": f"{BASE}/register",
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                    "token_endpoint_auth_methods_supported": methods,
                },
            )
        if path == "/register":
            body = json.loads(request.content)
            seen.append(body)
            if refuse & body.keys():
                return httpx2.Response(status, json={"error": "invalid_client_metadata"})
            issued = {"client_id": "c1"} | ({"client_secret": "s1"} if secret_only else {})
            return httpx2.Response(201, json=body | issued)
        return httpx2.Response(401)

    async def consent(url: str) -> None:
        raise _ReachedConsent

    async def callback() -> Any:
        raise _ReachedConsent

    async def run() -> None:
        storage = mcp_oauth.SecretTokenStorage(SecretStore(), "s")
        provider = mcp_oauth._Provider(
            f"{BASE}/mcp",
            mcp_oauth._metadata("http://127.0.0.1:5000/callback"),
            storage,
            consent,
            callback,
        )
        transport = httpx2.MockTransport(answer)
        async with httpx2.AsyncClient(auth=provider, transport=transport) as http:
            await http.post(f"{BASE}/mcp", json={})

    with pytest.raises(_ReachedConsent):
        anyio.run(run)
    return seen


def test_the_consent_page_gets_spas_name_page_and_icon():
    (body,) = _registrations(refuse=set())
    assert body["client_name"] == "SPA (Small Personal Agent)"
    assert body["client_uri"] == mcp_oauth.CLIENT_PAGE
    assert body["logo_uri"] == mcp_oauth.CLIENT_LOGO
    for url in (body["client_uri"], body["logo_uri"]):
        assert url.startswith("https://")
    assert "/main/" not in body["logo_uri"], "a branch address breaks when the file moves"


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("secret_only", [False, True])
def test_a_server_that_refuses_the_icon_is_asked_again_without_it(status: int, secret_only: bool):
    first, second = _registrations(refuse={"logo_uri"}, status=status, secret_only=secret_only)
    assert "logo_uri" in first
    assert second == {k: v for k, v in first.items() if k not in ("client_uri", "logo_uri")}
