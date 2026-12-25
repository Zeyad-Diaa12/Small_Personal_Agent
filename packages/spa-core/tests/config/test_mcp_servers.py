"""Connected servers in the settings file: what loads, and what ends a permission (ADR-0078)."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.config import McpServerSettings, Settings

# Identities recorded before the own-app fields existed. Trust, tool approvals and saved
# sign-ins are filed under them, so servers saved by an earlier version must keep them.
SAVED: list[tuple[dict[str, Any], str]] = [
    (
        {"name": "Stdio", "id": "s-stdio", "command": "tool", "args": ["--a", "b"]},
        "0a8b4e9585d5be98f99745af",
    ),
    (
        {"name": "Local", "id": "s-local", "url": "http://127.0.0.1:3000/mcp"},
        "8b7ae62f0f3002a09bef9577",
    ),
    (
        {"name": "Remote", "id": "s-remote", "url": "https://mcp.example.org/mcp",
         "header_keys": ["X-Key"]},
        "5e436b7ba636a1fe6b717e86",
    ),
    (
        {"name": "Signed", "id": "s-oauth", "url": "https://mcp.example.org/mcp", "auth": "oauth"},
        "50961f93ac3454e5d1c38194",
    ),
    ({"name": "notes"}, "c6b2e87170e338a1f0cabd99"),
]  # fmt: skip


@pytest.mark.parametrize(("saved", "identity"), SAVED)
def test_a_server_saved_earlier_loads_unchanged(saved: dict[str, Any], identity: str) -> None:
    server = Settings.from_dict({"mcp_servers": [saved]}).mcp_servers[0]
    assert server.identity() == identity
    assert server.client_id == "" and server.scopes == [] and server.issuer == ""
    assert server.redirect_host == "127.0.0.1"


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "sample-client"},
        {"scopes": ["read"]},
        {"issuer": "https://login.example.org"},
        {"redirect_host": "localhost"},
    ],
)
def test_a_sign_in_field_that_is_set_changes_the_identity(change: dict[str, Any]) -> None:
    saved: dict[str, Any] = {
        "name": "App",
        "id": "s-app",
        "url": "https://mcp.example.org/mcp",
        "auth": "own_app",
    }
    assert McpServerSettings(**saved, **change).identity() != McpServerSettings(**saved).identity()


def test_the_order_of_permissions_is_not_a_change() -> None:
    saved: dict[str, Any] = {
        "name": "App",
        "id": "s-app",
        "url": "https://mcp.example.org/mcp",
        "auth": "own_app",
    }
    one = McpServerSettings(**saved, scopes=["read", "write"])
    assert one.identity() == McpServerSettings(**saved, scopes=["write", "read"]).identity()


def test_new_ways_to_connect_are_saved() -> None:
    for auth in ("own_app", "service"):
        server = McpServerSettings(
            name="App",
            url="https://mcp.example.org/mcp",
            auth=auth,
            client_id="  sample-client ",
            scopes=["read", "read", "bad scope", 3],  # type: ignore[list-item]
            issuer="https://login.example.org",
        )
        assert (server.auth, server.client_id, server.scopes) == (auth, "sample-client", ["read"])
        again = Settings.from_dict(Settings(mcp_servers=[server]).to_dict()).mcp_servers[0]
        assert again == server


@pytest.mark.parametrize(
    "issuer", ["http://login.example.org", "login.example.org", "https://a:b@login.example.org", 3]
)
def test_a_sign_in_server_address_must_be_https_or_this_computer(issuer: Any) -> None:
    elsewhere: Any = "10.0.0.1"
    server = McpServerSettings(name="App", auth="own_app", issuer=issuer, redirect_host=elsewhere)
    assert server.issuer == "" and server.redirect_host == "127.0.0.1"
