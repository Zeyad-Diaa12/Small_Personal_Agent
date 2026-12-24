"""A connected service's sign-in ends while SPA uses it (ADR-0078 §6): the call says which
service in a typed error, is sent at most once, and the task ends with its work saved."""

from __future__ import annotations

import time
from collections.abc import Iterator

import anyio
import httpx2
import pytest
from spa_core.config import McpServerSettings
from spa_core.integrations import mcp_oauth
from spa_core.integrations.mcp import McpManager
from spa_core.storage.secrets import SecretStore
from spa_core.tools.base import SignInEnded

from .test_mcp_own_app import SERVER_ID, Connected
from .vendor_server import Vendor

KEY = "Bearer sample-key"


@pytest.fixture(scope="module")
def _vendor() -> Iterator[Vendor]:
    made = Vendor()
    made.start()
    yield made
    made.stop()


@pytest.fixture
def vendor(_vendor: Vendor) -> Vendor:
    _vendor.reset()
    return _vendor


def _status(manager: McpManager, name: str, wanted: str) -> str:
    """The server's state once it is ``wanted``; the connection closes on its own thread."""
    for _ in range(200):
        if manager.status.get(name, {}).get("state") == wanted:
            break
        time.sleep(0.02)
    return str(manager.status.get(name, {}).get("state"))


# ---- the typed error ---------------------------------------------------------------------
@pytest.mark.parametrize("auth", ["oauth", "own_app", "service"])
def test_a_sign_in_that_cannot_be_renewed_names_the_server(vendor: Vendor, auth: str) -> None:
    vendor.registers = True  # one-click sign-in registers itself
    made = Connected(vendor, auth)
    try:
        made.sign_in()
        tool = made.start()
        vendor.on_call, vendor.reject_token = "401", True
        with pytest.raises(SignInEnded) as ended:
            tool.run({})
        error = ended.value
        assert (error.server_id, error.name, error.key) == (SERVER_ID, "vendor", False)
        assert vendor.calls == 1
        assert _status(made.manager, "vendor", "sign_in") == "sign_in"  # as before
    finally:
        made.manager.stop()


def test_a_sign_in_that_ended_before_the_call_sends_nothing(vendor: Vendor) -> None:
    made = Connected(vendor)
    try:
        made.sign_in()
        tool = made.start()
        vendor.reject_token = True
        made.end_soon()
        with pytest.raises(SignInEnded):
            tool.run({})
        assert vendor.calls == 0
    finally:
        made.manager.stop()


def _keyed(vendor: Vendor) -> tuple[McpManager, McpServerSettings]:
    """A server that takes a key in a header and has no sign-in."""
    vendor.tokens.add(KEY.removeprefix("Bearer "))
    server = McpServerSettings(
        id="s-keyed", name="keyed", url=vendor.url, header_keys=["Authorization"]
    )
    store = SecretStore()
    store.set("mcp/s-keyed/header/Authorization", KEY)
    return McpManager(lambda method, params: None, store), server


def test_a_refused_key_names_the_server_too(vendor: Vendor) -> None:
    manager, server = _keyed(vendor)
    try:
        manager.start([server])
        [tool] = manager.tools
        vendor.on_call = "401"
        with pytest.raises(SignInEnded) as ended:
            tool.run({})
        assert (ended.value.server_id, ended.value.key) == ("s-keyed", True)
        assert vendor.calls == 1 and "sample-key" not in str(ended.value)
    finally:
        manager.stop()


@pytest.mark.parametrize(("keys", "refused"), [(["X-Api-Key"], True), ([], False)])
def test_without_a_sign_in_only_a_server_with_a_key_keeps_a_refused_call(
    keys: list[str], refused: bool
) -> None:
    server = McpServerSettings(name="plain", url="https://example.org/mcp", header_keys=keys)

    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401)

    async def call() -> mcp_oauth.ConnectionAuth:
        auth = mcp_oauth.connect_auth(server.url, None, server)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer), auth=auth) as http:
            await http.post(server.url, json={"method": "tools/call"})
        return auth

    assert (anyio.run(call).refused is not None) is refused
