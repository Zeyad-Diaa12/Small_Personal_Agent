"""What the bundled MCP catalog promises, and how its links open (ADR-0068). All offline."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import pytest
from spa_core.integrations.mcp_catalog import load_catalog
from spa_core.services.mcp_service import McpService


def test_everyday_services_are_listed_with_the_mode_their_vendor_supports():
    entries = load_catalog().by_id()
    # Google and Microsoft run these servers but accept only an app the user's own project or
    # organization registered, so a Connect button would fail.
    for entry_id in ("gmail", "google-calendar", "google-drive", "outlook"):
        entry = entries[entry_id]
        assert entry.auth_mode == "unsupported", entry_id
        assert entry.unsupported_reason.endswith(".")
        assert entry.host.endswith((".googleapis.com", ".cloud.microsoft"))
    # The mail services that can connect today.
    for entry_id in ("fastmail", "superhuman-mail", "zapier"):
        assert entries[entry_id].auth_mode == "oauth", entry_id


@pytest.mark.parametrize("entry_id", ["vercel", "ramp", "gamma", "dropbox", "strava"])
def test_servers_whose_docs_limit_sign_in_to_approved_apps_offer_no_connect(entry_id: str):
    # Their public metadata advertises open client registration; their docs say otherwise.
    entry = load_catalog().by_id()[entry_id]
    assert entry.auth_mode == "unsupported"
    assert entry.unsupported_reason


def test_mail_suggestions_point_at_services_that_can_connect():
    catalog = load_catalog()
    connectable = {e.name for e in catalog.entries if e.auth_mode != "unsupported"}
    for entry_id in ("gmail", "outlook"):
        reason = catalog.by_id()[entry_id].unsupported_reason
        assert "Zapier" in reason and "Superhuman Mail" in reason
    assert {"Zapier", "Superhuman Mail"} <= connectable


def test_docs_links_are_pages_for_people_not_sign_in_metadata():
    for entry in load_catalog().entries:
        path = urlsplit(entry.source_url).path
        assert "/.well-known/" not in path, entry.id
        assert not path.endswith((".json", ".md", ".txt", ".xml")), entry.id


def _service(opened: list[str], answer: Any = True) -> McpService:
    service = McpService.__new__(McpService)
    service._open_browser = lambda url: (opened.append(url), answer)[1]
    return service


def test_a_clicked_link_opens_in_the_users_browser():
    opened: list[str] = []
    assert _service(opened).open_link(" https://example.com/docs?a=1#setup ") == {"opened": True}
    assert opened == ["https://example.com/docs?a=1#setup"]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://example.com/docs",
        "file:///C:/Windows/System32/calc.exe",
        "javascript:alert(1)",
        "ms-settings:privacy",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "https://localhost./x",
        "https://localhost.:8443/x",
        "https://example.com:invalid/docs",
        "https://example.com:65536/docs",
        "https://example.com:0/docs",
        "https://example .com/docs",
        "https://user:secret@example.com/",
        "C:\\Windows\\System32\\calc.exe",
    ],
)
def test_only_remote_https_links_open(url: str):
    opened: list[str] = []
    with pytest.raises(ValueError, match="can't open this link"):
        _service(opened).open_link(url)
    assert opened == []


def test_a_browser_that_does_not_open_is_reported():
    with pytest.raises(ValueError, match="did not open"):
        _service([], answer=False).open_link("https://example.com/docs")
