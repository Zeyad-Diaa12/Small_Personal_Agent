"""Setting up the user's own app from Settings (ADR-0078). Only servers on 127.0.0.1."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from spa_core.app import Application
from spa_core.config import McpServerSettings, Settings, mcp_url_problem
from spa_core.integrations import mcp_oauth
from spa_core.integrations.mcp_catalog import BundledCatalog, CatalogEntry
from spa_core.storage.secrets import SecretStore

from ..integrations.vendor_server import CLIENT_ID, CLIENT_SECRET, Vendor, browse, free_port


@pytest.fixture(autouse=True)
def callback_port(monkeypatch: pytest.MonkeyPatch) -> int:
    port = free_port()
    monkeypatch.setattr(mcp_oauth, "CALLBACK_PORT", port)
    return port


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


class Spa:
    """The app with its secrets in memory, and what it told the Settings page."""

    def __init__(self, folder: Path) -> None:
        self.app = Application(folder)
        self.app.secrets = self.app.mcp.secrets = SecretStore()
        self.events: list[tuple[str, dict[str, Any]]] = []

        def keep(method: str, params: dict[str, Any]) -> None:
            self.events.append((method, params))

        self.app.server.emit = self.app.mcp._on_event = self.app.mcp_service._emit = keep  # type: ignore[method-assign]
        self.app.mcp_service._open_browser = browse

    def ended(self, method: str, after: int = 0) -> dict[str, Any]:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            for name, params in self.events[after:]:
                if name == method and params.get("state") in ("done", "failed", "cancelled"):
                    return params
            time.sleep(0.02)
        raise AssertionError(f"no end of {method}: {self.events}")

    def connect(self, vendor: Vendor, **fields: Any) -> dict[str, Any]:
        params = {
            "url": vendor.url,
            "name": "vendor",
            "auth_mode": "own_app",
            "client_id": CLIENT_ID,
            "secret": CLIENT_SECRET,
            "scopes": ["read", "write"],
            "issuer": vendor.base,
        }
        start = len(self.events)
        self.app.mcp_service.connect(params | fields)
        return self.ended("mcp.connect", start)

    @property
    def server(self) -> McpServerSettings:
        return self.app.settings.mcp_servers[0]

    def secret(self) -> str | None:
        return self.app.secrets.get(f"mcp/{self.server.id}/app/secret")

    def signed_in(self) -> bool:
        return self.app.mcp.token_storage(self.server).signed_in()

    def allow(self) -> str:
        """Trusts the server and stops its tool asking; returns the tool's permission key."""
        key = f"mcp/{self.server.identity()}/send"
        data = self.app.settings.to_dict()
        data["mcp_servers"][0]["trusted_for_auto"] = True
        data["tool_approvals"] = {key: "never"}
        data["always_allow"] = [key]
        data["risk_overrides"] = {key: "read_only"}
        self.app.apply_settings(Settings.from_dict(data))
        return key

    def allowed(self) -> list[object]:
        s = self.app.settings
        return [self.server.trusted_for_auto, s.tool_approvals, s.always_allow, s.risk_overrides]

    def change(self, **fields: Any) -> None:
        data = self.app.settings.to_dict()
        data["mcp_servers"][0].update(fields)
        self.app.apply_settings(Settings.from_dict(data))


NOTHING: list[object] = [False, {}, [], {}]


@pytest.fixture
def spa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Spa]:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    made = Spa(tmp_path)
    yield made
    made.app.mcp_service.stop()


def test_connecting_with_your_own_app(vendor: Vendor, spa: Spa, tmp_path: Path) -> None:
    done = spa.connect(vendor)
    assert done["state"] == "done", done
    server = spa.server
    assert (server.auth, server.client_id, server.scopes, server.issuer) == (
        "own_app",
        CLIENT_ID,
        ["read", "write"],
        vendor.base,
    )
    assert spa.secret() == CLIENT_SECRET and spa.signed_in()
    assert vendor.registrations == 0
    summary = spa.app.mcp_secrets()[server.id]
    assert summary["has_app_secret"] is True and summary["signed_in"] is True
    said = json.dumps([spa.events, summary, spa.app.settings.to_dict()])
    written = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    for hidden in (CLIENT_SECRET, "sample-code", *vendor.tokens):
        assert hidden not in said and hidden.encode() not in written


def test_connecting_a_service_account(vendor: Vendor, spa: Spa) -> None:
    spa.app.mcp_service._open_browser = None  # no one to ask
    assert spa.connect(vendor, auth_mode="service")["state"] == "done"
    assert spa.server.auth == "service" and spa.signed_in()
    assert [r["grant_type"] for r in vendor.token_requests] == ["client_credentials"]


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        ({"client_id": ""}, "client ID"),
        ({"issuer": ""}, "sign-in server"),
        ({"scopes": "read write"}, "permission"),
        ({"scopes": ["read write"]}, "permission"),
        ({"auth_mode": "service", "secret": ""}, "secret"),
        ({"secret": "two\nlines"}, "one line"),
    ],
)
def test_what_is_missing_is_said_before_anything_is_sent(
    vendor: Vendor, spa: Spa, fields: dict[str, Any], said: str
) -> None:
    with pytest.raises(ValueError, match=said):
        spa.connect(vendor, **fields)
    assert vendor.seen == [] and spa.app.settings.mcp_servers == []


def test_a_wrong_sign_in_server_leaves_nothing_behind(
    vendor: Vendor, spa: Spa, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        done = spa.connect(vendor, issuer="http://127.0.0.1:9")
    assert done["state"] == "failed" and "sign-in server" in done["detail"]
    assert spa.app.settings.mcp_servers == [] and spa.app.secrets.names("mcp/") == []
    assert vendor.token_requests == [] and CLIENT_SECRET not in caplog.text


def test_connecting_again_keeps_the_saved_app(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor)
    again = spa.connect(vendor, client_id="", secret="", issuer="", scopes=None)
    assert again["state"] == "done", again
    assert spa.secret() == CLIENT_SECRET and spa.server.scopes == ["read", "write"]
    assert vendor.token_requests[-1]["client_secret"] == CLIENT_SECRET


def test_signing_out_keeps_the_app_secret(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor)
    spa.app.mcp_sign_out(spa.server.id)
    assert not spa.signed_in() and spa.secret() == CLIENT_SECRET
    start = len(spa.events)
    spa.app.mcp_sign_in(spa.server.id)
    assert spa.ended("mcp.sign_in", start)["state"] == "done"
    assert spa.signed_in() and spa.secret() == CLIENT_SECRET


def test_a_signed_out_service_account_stays_signed_out(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor, auth_mode="service")
    spa.app.mcp_sign_out(spa.server.id)
    spa.app.mcp_service.start()
    deadline = time.monotonic() + 10
    while spa.app.mcp.status.get("vendor", {}).get("state") != "sign_in":
        assert time.monotonic() < deadline, spa.app.mcp.status
        time.sleep(0.02)
    assert not spa.signed_in() and len(vendor.token_requests) == 1


def test_a_changed_list_of_permissions_ends_what_the_old_one_had(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor)
    spa.allow()
    old = spa.server.identity()
    grants_ended: list[str] = []
    spa.app.mcp_service._invalidate_read_grants = grants_ended.append
    generation = spa.app.secrets.get(f"mcp-poll/{spa.server.id}")
    spa.change(scopes=["read"])
    assert old in grants_ended
    assert spa.allowed() == NOTHING
    assert not spa.signed_in() and spa.app.secrets.names(f"mcp/{spa.server.id}/oauth/") == []
    assert spa.secret() == CLIENT_SECRET
    assert spa.app.secrets.get(f"mcp-poll/{spa.server.id}") != generation
    spa.change(scopes=["read", "write"])
    assert spa.allowed() == NOTHING  # changing back does not bring them back


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "another"},
        {"url": "http://127.0.0.1:9/mcp"},
        {"issuer": "http://127.0.0.1:9"},
    ],
)
def test_another_client_address_or_sign_in_server_drops_the_app_secret(
    vendor: Vendor, spa: Spa, change: dict[str, str]
) -> None:
    spa.connect(vendor)
    spa.change(**change)
    assert spa.secret() is None and not spa.signed_in()


def test_removing_the_server_removes_the_app_secret(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor)
    server_id = spa.server.id
    spa.app.mcp_disconnect(server_id)
    assert spa.app.secrets.names(f"mcp/{server_id}/") == []


@pytest.mark.parametrize("how", ["connect", "sign_in"])
def test_a_new_sign_in_may_be_another_account(vendor: Vendor, spa: Spa, how: str) -> None:
    spa.connect(vendor)
    spa.allow()
    data = spa.app.settings.to_dict()
    data["tool_approvals"]["mcp/other/send"] = "never"
    data["tool_approvals"][f"mcp/{spa.server.identity()}/read"] = "ask"
    spa.app.apply_settings(Settings.from_dict(data))
    if how == "connect":
        assert spa.connect(vendor)["state"] == "done"
    else:
        start = len(spa.events)
        spa.app.mcp_sign_in(spa.server.id)
        assert spa.ended("mcp.sign_in", start)["state"] == "done"
    trusted, approvals, always, risks = spa.allowed()
    assert (trusted, always, risks) == (False, [], {})
    assert approvals == {"mcp/other/send": "never", f"mcp/{spa.server.identity()}/read": "ask"}


def test_a_sign_in_whose_permissions_cannot_be_taken_back_is_not_kept(
    vendor: Vendor, spa: Spa, monkeypatch: pytest.MonkeyPatch
) -> None:
    spa.connect(vendor)
    spa.allow()
    before = spa.app.secrets.names(f"mcp/{spa.server.id}/oauth/")
    tokens = f"mcp/{spa.server.id}/oauth/{spa.server.identity()}/tokens"
    signed_in = spa.app.secrets.get(tokens)
    allowed = spa.allowed()

    def fail(_settings: Settings) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("spa_core.app.save_settings", fail)
    start = len(spa.events)
    spa.app.mcp_sign_in(spa.server.id)
    assert spa.ended("mcp.sign_in", start)["state"] == "failed"
    # A new sign-in may be another account, so it never sits beside the old permissions.
    assert spa.app.secrets.get(tokens) == signed_in
    assert spa.app.secrets.names(f"mcp/{spa.server.id}/oauth/") == before
    assert spa.allowed() == allowed


def test_setting_and_deleting_the_app_secret(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor, secret="")
    assert spa.secret() is None
    service = spa.app.mcp_service
    generation = spa.app.secrets.get(f"mcp-poll/{spa.server.id}")
    service.set_app_secret(spa.server.id, f"  {CLIENT_SECRET} ")
    assert spa.secret() == CLIENT_SECRET
    assert spa.app.secrets.get(f"mcp-poll/{spa.server.id}") != generation
    assert service.secrets_summary()[spa.server.id]["has_app_secret"] is True
    service.delete_app_secret(spa.server.id)
    assert spa.secret() is None
    with pytest.raises(ValueError, match="one line"):
        service.set_app_secret(spa.server.id, "a\nb")
    spa.change(auth="oauth")
    with pytest.raises(ValueError, match="own app"):
        service.set_app_secret(spa.server.id, CLIENT_SECRET)


def test_the_secret_does_not_follow_to_another_sign_in_server(vendor: Vendor, spa: Spa) -> None:
    other = Vendor()
    other.start()
    try:
        spa.connect(vendor)
        vendor.tokens = other.tokens
        vendor.auth_servers = [other.base]
        done = spa.connect(vendor, issuer=other.base, secret="")
        assert done["state"] == "done", done
        assert spa.secret() is None
        assert all("client_secret" not in form for form in other.token_requests)
    finally:
        other.stop()


def test_looking_up_the_sign_in_server_sends_nothing_secret(
    vendor: Vendor, spa: Spa, callback_port: int
) -> None:
    found = spa.app.mcp_service.auth_server(vendor.url)
    assert found["issuer"] == vendor.base and mcp_url_problem(found["issuer"]) is None
    assert (found["token_host"], found["authorize_host"]) == ("127.0.0.1", "127.0.0.1")
    assert found["scopes_offered"] == vendor.scopes_offered
    assert found["redirect_uris"] == [
        f"http://127.0.0.1:{callback_port}/callback",
        f"http://localhost:{callback_port}/callback",
    ]
    assert vendor.token_requests == [] and vendor.authorizations == []
    assert all(sent == "" for _, sent in vendor.seen)
    with pytest.raises(ValueError, match="https"):
        spa.app.mcp_service.auth_server("http://mcp.example.org/mcp")


def _listed(spa: Spa, vendor: Vendor, **fields: Any) -> None:
    """Puts one marketplace entry for ``vendor`` in place of the bundled catalogue."""
    entry = CatalogEntry(
        id="sample",
        name="Sample",
        category="work",
        description="A sample service.",
        url=vendor.url,
        source_url="https://developer.example.org/docs",
        verified_at="2026-12-24",
        **fields,
    )
    spa.app.mcp_service._get_catalog = lambda: BundledCatalog((), (entry,))


def test_a_marketplace_entry_for_your_own_app(vendor: Vendor, spa: Spa) -> None:
    _listed(
        spa,
        vendor,
        auth_mode="own_app",
        setup_url="https://developer.example.org/apps",
        scopes=("read",),
        redirect_host="localhost",
        needs_secret=True,
    )
    params = {"catalog_id": "sample", "client_id": CLIENT_ID, "issuer": vendor.base}
    with pytest.raises(ValueError, match="secret"):
        spa.app.mcp_service.connect(params)
    start = len(spa.events)
    spa.app.mcp_service.connect(params | {"secret": CLIENT_SECRET})
    assert spa.ended("mcp.connect", start)["state"] == "done"
    server = spa.server
    assert (server.auth, server.scopes, server.redirect_host) == ("own_app", ["read"], "localhost")
    assert vendor.authorizations[0]["redirect_uri"].startswith("http://localhost:")


def test_a_marketplace_key_with_two_headers(vendor: Vendor, spa: Spa) -> None:
    _listed(
        spa,
        vendor,
        auth_mode="api_key",
        key_header="Authorization",
        key_prefix="Bearer ",
        key_label="Token",
        key_url="https://developer.example.org/keys",
        second_key_header="X-App-Key",
        second_key_label="App key",
    )
    vendor.tokens.add("sample-token")
    with pytest.raises(ValueError, match="API key"):
        spa.app.mcp_service.connect({"catalog_id": "sample", "secret": "sample-token"})
    params = {"catalog_id": "sample", "secret": "sample-token", "second_secret": "sample-app-key"}
    spa.app.mcp_service.connect(params)
    assert spa.ended("mcp.connect")["state"] == "done"
    assert spa.server.header_keys == ["Authorization", "X-App-Key"]
    assert "sample-app-key" in vendor.app_keys
    assert spa.app.mcp.headers(spa.server)["Authorization"] == "Bearer sample-token"
    assert "sample-app-key" not in json.dumps([spa.events, spa.app.settings.to_dict()])


def test_the_rpc_names(vendor: Vendor, spa: Spa) -> None:
    handlers = spa.app.server._handlers
    assert handlers["mcp.auth_server"]({"url": vendor.url})["issuer"] == vendor.base
    spa.connect(vendor, secret="")
    given = {"server_id": spa.server.id, "secret": CLIENT_SECRET}
    assert CLIENT_SECRET not in json.dumps(handlers["mcp.set_app_secret"](given))
    assert handlers["mcp.secrets"]({})[spa.server.id]["has_app_secret"] is True
    handlers["mcp.delete_app_secret"]({"server_id": spa.server.id})
    assert spa.secret() is None


def test_a_server_that_asks_for_more_is_not_given_it(vendor: Vendor, spa: Spa) -> None:
    spa.connect(vendor)
    vendor.on_list = "403"
    spa.app.mcp_service.start()
    deadline = time.monotonic() + 10
    while "admin" not in spa.app.mcp.status.get("vendor", {}).get("detail", ""):
        assert time.monotonic() < deadline, spa.app.mcp.status
        time.sleep(0.02)
    assert len(vendor.authorizations) == 1


def test_messages_name_only_real_permissions() -> None:
    said = mcp_oauth.more_scopes_message('admin "and-also" <b>')
    assert "admin" in said and "<b>" not in said and '"' not in said
