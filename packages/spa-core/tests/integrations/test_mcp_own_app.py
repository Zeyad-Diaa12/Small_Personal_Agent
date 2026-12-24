"""The user's own app and service accounts (ADR-0078). Only servers on 127.0.0.1."""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import anyio
import httpx2
import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from spa_core.config import McpServerSettings
from spa_core.integrations import mcp_oauth
from spa_core.integrations.mcp import McpManager
from spa_core.storage.secrets import SecretStore
from spa_core.tools.base import EffectUnknown, Tool, ToolFailed

from .vendor_server import CLIENT_ID, CLIENT_SECRET, SlashServer, Vendor, browse

SERVER_ID = "s-vendor"


@pytest.fixture(scope="module")
def _vendors() -> Iterator[tuple[Vendor, Vendor]]:
    pair = (Vendor(), Vendor())
    for vendor in pair:
        vendor.start()
    yield pair
    for vendor in pair:
        vendor.stop()


@pytest.fixture
def vendor(_vendors: tuple[Vendor, Vendor]) -> Vendor:
    _vendors[0].reset()
    return _vendors[0]


@pytest.fixture
def other(_vendors: tuple[Vendor, Vendor]) -> Vendor:
    _vendors[1].reset()
    return _vendors[1]


class Connected:
    """One server of the user's, its secrets and the manager that runs it."""

    def __init__(self, vendor: Vendor, auth: str = "own_app", **fields: Any) -> None:
        values: dict[str, Any] = {
            "id": SERVER_ID,
            "name": "vendor",
            "url": vendor.url,
            "auth": auth,
            "client_id": CLIENT_ID,
            "scopes": ["read", "write"],
            "issuer": vendor.base,
        }
        self.server = McpServerSettings(**(values | fields))
        self.store = SecretStore()
        self.store.set(f"mcp/{SERVER_ID}/app/secret", CLIENT_SECRET)
        self.manager = McpManager(lambda method, params: None, self.store)

    def prefix(self) -> str:
        return f"mcp/{SERVER_ID}/oauth/{self.server.identity()}/"

    def sign_in(self, **kwargs: Any) -> None:
        self.manager.sign_in(self.server, kwargs.pop("browser", browse), timeout=10, **kwargs)

    def start(self) -> Tool:
        self.manager.start([self.server])
        return self.manager.tools[0]

    def end_soon(self) -> None:
        self.store.set(self.prefix() + "expires_at", str(time.time() + 30))

    def tokens(self) -> dict[str, str]:
        return json.loads(self.store.get(self.prefix() + "tokens") or "{}")


@pytest.fixture
def signed_in(vendor: Vendor, request: pytest.FixtureRequest) -> Iterator[Connected]:
    made = Connected(vendor, getattr(request, "param", "own_app"))
    made.sign_in()
    try:
        yield made
    finally:
        made.manager.stop()


def _grants(vendor: Vendor) -> list[str]:
    return [r["grant_type"] for r in vendor.token_requests]


# ---- connecting ---------------------------------------------------------------------------


def test_your_own_app_signs_in_with_its_client_and_never_registers(
    vendor: Vendor, callback_port: int
) -> None:
    made = Connected(vendor)
    try:
        made.sign_in()
        asked = vendor.authorizations[0]
        assert asked["client_id"] == CLIENT_ID and asked["scope"] == "read write"
        assert asked["redirect_uri"] == f"http://127.0.0.1:{callback_port}/callback"
        assert asked["code_challenge_method"] == "S256"
        assert vendor.token_requests[0]["client_secret"] == CLIENT_SECRET
        assert made.start().run({"text": "hi"}) == "sent:hi"
        assert vendor.registrations == 0 and vendor.calls == 1
    finally:
        made.manager.stop()


def test_without_permissions_none_are_asked_for(vendor: Vendor) -> None:
    Connected(vendor, scopes=[]).sign_in()
    assert "scope" not in vendor.authorizations[0]


def test_a_vendor_that_needs_localhost_gets_that_address(
    vendor: Vendor, callback_port: int
) -> None:
    Connected(vendor, redirect_host="localhost").sign_in()
    asked = vendor.authorizations[0]
    assert asked["redirect_uri"] == f"http://localhost:{callback_port}/callback"


def test_a_service_account_signs_in_without_a_browser(vendor: Vendor) -> None:
    def no_browser(address: str) -> None:
        raise AssertionError("a service account has no one to ask")

    made = Connected(vendor, "service")
    try:
        made.sign_in(browser=no_browser)
        assert _grants(vendor) == ["client_credentials"]
        assert vendor.token_requests[0]["scope"] == "read write"
        assert vendor.token_requests[0]["client_secret"] == CLIENT_SECRET
        assert made.start().run({"text": "hi"}) == "sent:hi"
        assert vendor.registrations == 0
    finally:
        made.manager.stop()


def test_a_taken_port_is_said_plainly_and_no_other_is_used(
    vendor: Vendor, callback_port: int
) -> None:
    made = Connected(vendor)
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", callback_port))
        holder.listen()
        with pytest.raises(mcp_oauth.SignInFailed, match=f"Port {callback_port}"):
            made.sign_in()
    assert vendor.authorizations == [] and vendor.token_requests == []
    # The same port serves one sign-in after the next.
    made.sign_in()
    made.sign_in()
    assert len(vendor.authorizations) == 2


def test_cancelling_in_the_browser_keeps_nothing(vendor: Vendor) -> None:
    made = Connected(vendor)
    cancel = threading.Event()
    with pytest.raises(mcp_oauth.SignInCancelled):
        made.sign_in(browser=lambda address: cancel.set(), cancel=cancel)
    assert made.store.names(f"mcp/{SERVER_ID}/oauth/") == []
    assert vendor.token_requests == []


def test_a_refused_client_is_not_replaced_by_registering(vendor: Vendor) -> None:
    vendor.reject_token = True
    made = Connected(vendor)
    with pytest.raises(mcp_oauth.SignInFailed) as failed:
        made.sign_in()
    assert vendor.registrations == 0
    assert CLIENT_SECRET not in str(failed.value) and "sample-code" not in str(failed.value)


# ---- where the secret may go --------------------------------------------------------------


@pytest.mark.parametrize("auth", ["own_app", "service"])
def test_the_secret_goes_only_to_the_saved_sign_in_server(
    vendor: Vendor, other: Vendor, auth: str
) -> None:
    made = Connected(vendor, auth)
    try:
        made.sign_in()
        tool = made.start()
        other.tokens = vendor.tokens
        vendor.auth_servers = [other.base]
        made.end_soon()
        with pytest.raises(mcp_oauth.SignInNeeded):
            tool.run({})
        with pytest.raises(mcp_oauth.SignInFailed, match="sign-in server"):
            made.sign_in()
        assert other.token_requests == [] and other.authorizations == []
        assert vendor.calls == 0
    finally:
        made.manager.stop()


@pytest.mark.parametrize("auth", ["own_app", "service"])
def test_without_a_saved_sign_in_server_nothing_is_sent(vendor: Vendor, auth: str) -> None:
    made = Connected(vendor, auth, issuer="")
    with pytest.raises(mcp_oauth.SignInFailed, match="sign-in server"):
        made.sign_in()
    assert vendor.seen == []


def test_the_token_address_comes_from_the_saved_servers_own_metadata(
    vendor: Vendor, other: Vendor
) -> None:
    # ``vendor`` is the MCP server; it serves a document of its own that names ``other`` as issuer.
    vendor.tokens = other.tokens
    vendor.auth_servers = [other.base]
    vendor.issuer = other.base
    made = Connected(vendor, issuer=other.base)
    made.sign_in()
    assert vendor.token_requests == [] and len(other.token_requests) == 1


def test_metadata_that_names_another_issuer_is_refused(vendor: Vendor) -> None:
    vendor.issuer = "http://127.0.0.1:9"
    with pytest.raises(mcp_oauth.SignInFailed, match="sign-in server"):
        Connected(vendor).sign_in()
    assert vendor.authorizations == [] and vendor.token_requests == []


def test_a_token_address_on_plain_http_elsewhere_is_refused(vendor: Vendor) -> None:
    vendor.token_endpoint = "http://login.example.org/token"  # noqa: S105
    with pytest.raises(mcp_oauth.SignInFailed, match="https"):
        Connected(vendor).sign_in()
    assert vendor.authorizations == []


def test_an_answer_from_another_issuer_is_refused(vendor: Vendor) -> None:
    vendor.iss = "http://127.0.0.1:9"
    made = Connected(vendor)
    with pytest.raises(mcp_oauth.SignInFailed, match="iss"):
        made.sign_in()
    assert vendor.token_requests == []
    vendor.iss = vendor.base
    made.sign_in()


def test_a_registered_client_keeps_to_the_server_that_registered_it(vendor: Vendor) -> None:
    made = _registered(vendor, issuer="http://127.0.0.1:9")
    try:
        tool = made.start()
        made.end_soon()
        with pytest.raises(mcp_oauth.SignInNeeded):
            tool.run({})
        assert vendor.token_requests == []
    finally:
        made.manager.stop()


def _registered(vendor: Vendor, issuer: str) -> Connected:
    """A server signed in by one-click sign-in: a client SPA registered, and its tokens."""
    made = Connected(vendor, "oauth", client_id="", scopes=[], issuer="")
    storage = made.manager.token_storage(made.server)
    client = OAuthClientInformationFull.model_validate(
        {
            "client_id": "registered-client",
            "redirect_uris": ["http://127.0.0.1:9/callback"],
            "token_endpoint_auth_method": "none",
            "issuer": issuer,
        }
    )
    tokens = OAuthToken(access_token="registered-access", refresh_token="registered-refresh")  # noqa: S106
    anyio.run(storage.set_client_info, client)
    anyio.run(storage.set_tokens, tokens)
    vendor.tokens.add("registered-access")
    return made


# ---- each call goes out once --------------------------------------------------------------


@pytest.mark.parametrize("signed_in", ["own_app", "service"], indirect=True)
def test_a_sign_in_about_to_end_is_renewed_before_the_call(
    vendor: Vendor, signed_in: Connected
) -> None:
    tool = signed_in.start()
    before = signed_in.tokens()["access_token"]
    signed_in.end_soon()
    assert tool.run({"text": "hi"}) == "sent:hi"
    assert len(vendor.token_requests) == 2 and vendor.calls == 1
    assert signed_in.tokens()["access_token"] != before


@pytest.mark.parametrize("signed_in", ["own_app", "service"], indirect=True)
def test_a_call_refused_for_the_sign_in_is_sent_once(vendor: Vendor, signed_in: Connected) -> None:
    tool = signed_in.start()
    vendor.on_call = "401"
    with pytest.raises(ToolFailed, match="may be made again"):
        tool.run({})
    assert vendor.calls == 1 and len(vendor.token_requests) == 2
    vendor.on_call = ""
    assert tool.run({"text": "hi"}) == "sent:hi"
    assert vendor.calls == 2 and vendor.done == 1


def test_a_refused_call_with_no_way_to_renew_asks_for_a_sign_in(
    vendor: Vendor, signed_in: Connected, caplog: pytest.LogCaptureFixture
) -> None:
    tool = signed_in.start()
    refresh = signed_in.tokens()["refresh_token"]
    vendor.on_call, vendor.reject_token = "401", True
    with caplog.at_level(logging.DEBUG), pytest.raises(mcp_oauth.SignInNeeded) as failed:
        tool.run({})
    assert vendor.calls == 1
    for hidden in (CLIENT_SECRET, refresh):
        assert hidden not in str(failed.value) and hidden not in caplog.text


def test_a_call_that_needs_more_permission_names_it_and_is_sent_once(
    vendor: Vendor, signed_in: Connected
) -> None:
    tool = signed_in.start()
    vendor.on_call = "403"
    with pytest.raises(ToolFailed, match="admin"):
        tool.run({})
    assert vendor.calls == 1 and len(vendor.authorizations) == 1
    assert len(vendor.token_requests) == 1


def test_one_click_sign_ins_never_ask_for_more_by_themselves(vendor: Vendor) -> None:
    made = _registered(vendor, vendor.base)
    try:
        tool = made.start()
        vendor.on_call = "403"
        with pytest.raises(ToolFailed, match="admin"):
            tool.run({})
        assert vendor.calls == 1 and vendor.authorizations == [] and vendor.token_requests == []
    finally:
        made.manager.stop()


@pytest.mark.parametrize(
    ("answer", "said"),
    [("mismatch", "description"), ("input", "more input"), ("redirect", "did not run")],
)
def test_whatever_comes_back_the_call_is_not_sent_again(
    vendor: Vendor, signed_in: Connected, answer: str, said: str
) -> None:
    tool = signed_in.start()
    vendor.on_call = answer
    with pytest.raises(Exception, match=said):
        tool.run({})
    assert vendor.calls == 1 and vendor.done == 0


@pytest.mark.parametrize("status", [301, 302, 303])
def test_another_kind_of_redirect_leaves_the_outcome_unknown(
    vendor: Vendor, signed_in: Connected, status: int
) -> None:
    tool = signed_in.start()
    vendor.on_call, vendor.redirect_status = "redirect", status
    with pytest.raises(EffectUnknown, match="Check"):
        tool.run({})
    assert vendor.calls == 1


def test_an_older_server_gets_each_call_once_too(vendor: Vendor, signed_in: Connected) -> None:
    vendor.legacy = True
    tool = signed_in.start()
    vendor.on_call = "401"
    with pytest.raises(ToolFailed, match="may be made again"):
        tool.run({})
    assert vendor.calls == 1


# ---- renewing -----------------------------------------------------------------------------


@pytest.mark.parametrize("change", ["sign_out", "removal", "new_sign_in", "new_key"])
def test_a_renewal_that_ends_too_late_writes_nothing(
    vendor: Vendor, signed_in: Connected, change: str
) -> None:
    tool = signed_in.start()
    signed_in.end_soon()

    def kept() -> list[str | None]:
        return [signed_in.store.get(signed_in.prefix() + name) for name in ("tokens", "expires_at")]

    before = kept()

    def meanwhile() -> None:
        if change == "sign_out":
            signed_in.manager.token_storage(signed_in.server).sign_out()
        elif change == "removal":
            signed_in.store.delete_prefix(f"mcp/{SERVER_ID}/")
        elif change == "new_key":  # the tokens stay as they are; only the generation moves
            signed_in.manager.change_poll_credentials(signed_in.server)
        else:
            signed_in.store.set(f"mcp-poll/{SERVER_ID}", "the-next-sign-in")
            signed_in.store.set(signed_in.prefix() + "tokens", "newer")

    vendor.on_token = meanwhile
    with pytest.raises(mcp_oauth.SignInNeeded):
        tool.run({})
    if change == "new_key":
        assert kept() == before
    else:
        expected = "newer" if change == "new_sign_in" else None
        assert signed_in.store.get(signed_in.prefix() + "tokens") == expected
    assert vendor.calls == 0


def test_two_that_need_a_renewal_renew_once(vendor: Vendor, signed_in: Connected) -> None:
    signed_in.end_soon()
    vendor.token_delay = 0.3

    async def both() -> None:
        lock = anyio.Lock()
        signed_in.manager._renewals[SERVER_ID] = lock
        one, two = (signed_in.manager._auth(signed_in.server) for _ in range(2))
        async with anyio.create_task_group() as group:
            group.start_soon(one.ensure_fresh)
            group.start_soon(two.ensure_fresh)

    anyio.run(both)
    assert _grants(vendor) == ["authorization_code", "refresh_token"]


# ---- where the sign-in information is -----------------------------------------------------


@pytest.mark.parametrize("auth", ["own_app", "service", "oauth"])
def test_an_address_the_server_names_is_used_again_to_renew(
    vendor: Vendor, other: Vendor, auth: str
) -> None:
    vendor.own_path, vendor.tokens = True, other.tokens
    vendor.auth_servers = [other.base]
    if auth == "oauth":
        made = _registered(vendor, other.base)
        other.tokens.add("registered-access")
    else:
        made = Connected(vendor, auth, issuer=other.base)
        made.sign_in()
    try:
        tool = made.start()
        made.end_soon()
        assert tool.run({"text": "hi"}) == "sent:hi"
        assert other.token_requests and vendor.token_requests == []
    finally:
        made.manager.stop()


def test_a_saved_sign_in_without_the_address_asks_the_server_for_it(
    vendor: Vendor, other: Vendor
) -> None:
    vendor.own_path, vendor.tokens = True, other.tokens
    vendor.auth_servers = [other.base]
    made = Connected(vendor, issuer=other.base)
    made.sign_in()
    made.store.delete(made.prefix() + "resource_metadata")
    try:
        tool = made.start()
        made.end_soon()
        assert tool.run({"text": "hi"}) == "sent:hi"
        assert len(other.token_requests) == 2
    finally:
        made.manager.stop()


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("auth", ["own_app", "oauth"])
@pytest.mark.parametrize("document", ["resource_status", "metadata_status"])
def test_a_server_error_is_not_read_as_nothing_published(
    vendor: Vendor, auth: str, status: int, document: str
) -> None:
    if auth == "oauth":
        made = _registered(vendor, issuer="")
        made.store.set(
            made.prefix() + "client",
            made.store.get(made.prefix() + "client").replace('"issuer":""', '"issuer":null'),  # type: ignore[union-attr]
        )
    else:
        made = Connected(vendor)
        made.sign_in()
    try:
        tool = made.start()
        before = len(vendor.token_requests)
        setattr(vendor, document, status)
        made.end_soon()
        with pytest.raises(ToolFailed, match="did not run"):
            tool.run({})
        assert len(vendor.token_requests) == before and vendor.calls == 0
    finally:
        made.manager.stop()


# ---- a server that answers at another address of its own --------------------------------


def test_a_server_that_redirects_is_used_without_a_sign_in() -> None:
    server = SlashServer()
    server.start()
    made = Connected(server, "none", client_id="", scopes=[], issuer="")
    try:
        assert made.start().run({"text": "hi"}) == "sent:hi"
        assert server.call_paths == ["/mcp/"]  # one request, sent where the server answers
    finally:
        made.manager.stop()
        server.stop()


@pytest.mark.parametrize("auth", ["oauth", "own_app", "service"])
def test_a_server_that_redirects_signs_in_and_gets_each_call_once(
    vendor: Vendor, auth: str
) -> None:
    vendor.slash = vendor.registers = True
    fields = {"client_id": "", "scopes": [], "issuer": ""} if auth == "oauth" else {}
    made = Connected(vendor, auth, **fields)
    made.sign_in()
    try:
        assert made.start().run({"text": "hi"}) == "sent:hi"
        assert vendor.call_paths == ["/mcp/"] and vendor.done == 1
    finally:
        made.manager.stop()


@pytest.mark.parametrize("auth", ["own_app", "service"])
def test_a_redirecting_server_still_says_where_its_sign_in_information_is(
    vendor: Vendor, auth: str
) -> None:
    vendor.slash = vendor.own_path = True
    made = Connected(vendor, auth)
    made.sign_in()
    # Read from the named address: what it publishes says which server a token is for.
    assert vendor.token_requests[-1]["resource"] == vendor.url


def test_a_server_that_starts_redirecting_gets_the_call_once(
    vendor: Vendor, signed_in: Connected
) -> None:
    tool = signed_in.start()
    vendor.slash = True
    with pytest.raises(ToolFailed, match="did not run"):
        tool.run({})
    assert vendor.call_paths == ["/mcp"] and vendor.done == 0
    # Listing again finds the new address.
    deadline = time.monotonic() + 5
    while not any(path == "/mcp/" for path, _ in vendor.seen) and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.3)
    assert tool.run({"text": "hi"}) == "sent:hi"
    assert vendor.call_paths == ["/mcp", "/mcp/"]


def test_a_redirect_to_another_site_is_not_followed(vendor: Vendor) -> None:
    other = Vendor()
    other.start()
    vendor.moved_to = other.url
    try:
        with pytest.raises(Exception, match="not followed"):
            Connected(vendor).sign_in()
        assert other.seen == []
    finally:
        other.stop()


@pytest.mark.parametrize(
    ("there", "allowed"),
    [
        ("http://example.org/mcp/", True),
        ("https://example.org/mcp", True),
        ("https://example.org:8443/mcp", False),
        ("http://example.org:8080/mcp", False),
        ("http://files.example.org/mcp", False),
    ],
)
def test_a_redirect_may_only_stay_on_the_same_site(there: str, allowed: bool) -> None:
    here = httpx2.URL("http://example.org/mcp")
    assert mcp_oauth._same_site(here, httpx2.URL(there)) is allowed


# ---- answers that are not for this sign-in ------------------------------------------------


@pytest.mark.parametrize("state", ["", "another"])
def test_an_answer_to_another_sign_in_sends_nothing(vendor: Vendor, state: str) -> None:
    vendor.state = state
    with pytest.raises(mcp_oauth.SignInFailed, match="did not belong"):
        Connected(vendor).sign_in()
    assert vendor.token_requests == []


@pytest.mark.parametrize("auth", ["own_app", "service"])
def test_sign_in_information_for_another_address_sends_nothing(vendor: Vendor, auth: str) -> None:
    vendor.resource = f"{vendor.base}/another"
    with pytest.raises(mcp_oauth.SignInFailed, match="another address"):
        Connected(vendor, auth).sign_in()
    assert vendor.token_requests == [] and vendor.authorizations == []


def test_an_unreachable_sign_in_server_leaves_the_connection_up(vendor: Vendor) -> None:
    made = Connected(vendor)
    made.sign_in()
    try:
        tool = made.start()
        vendor.token_endpoint = "http://127.0.0.1:9/token"  # noqa: S105  nothing listens there
        made.end_soon()
        with pytest.raises(ToolFailed, match="could not be renewed") as failed:
            tool.run({})
        assert failed.value.kind == "EXTERNAL_RATE_OR_BLOCK"
        time.sleep(0.3)
        assert made.manager.tools == [tool]
        assert made.manager.status["vendor"]["state"] == "connected"
    finally:
        made.manager.stop()


def test_finding_the_sign_in_server_can_still_be_stopped(
    vendor: Vendor, signed_in: Connected
) -> None:
    signed_in.end_soon()
    vendor.resource_delay = 3

    async def renew() -> float:
        started = time.monotonic()
        with anyio.move_on_after(0.3):
            await signed_in.manager._auth(signed_in.server).ensure_fresh()
        return time.monotonic() - started

    assert anyio.run(renew) < 2
