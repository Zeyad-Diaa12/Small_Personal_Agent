"""Catalogue entries for the user's own app, and keys that take two headers (ADR-0078)."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.integrations.mcp_catalog import CatalogEntry, validate_catalog_data

OWN_APP: dict[str, Any] = {
    "auth_mode": "own_app",
    "setup_url": "https://developer.example.org/apps",
    "scopes": ["files.read", "https://api.example.org/auth/mail"],
    "redirect_host": "localhost",
    "needs_secret": True,
    "notes": "Create a web app and add the return address.",
}
TWO_KEYS: dict[str, Any] = {
    "auth_mode": "api_key",
    "key_header": "Authorization",
    "key_prefix": "Bearer ",
    "key_label": "Token",
    "key_url": "https://developer.example.org/keys",
    "second_key_header": "X-App-Key",
    "second_key_label": "App key",
}


def _entry(fields: dict[str, Any]) -> CatalogEntry:
    server = {
        "id": "sample",
        "name": "Sample",
        "category": "work",
        "description": "Files of a sample service.",
        "url": "https://mcp.example.org/mcp",
        "source_url": "https://developer.example.org/docs",
        "verified_at": "2026-12-24",
        **fields,
    }
    data = {"categories": [{"id": "work", "label": "Work"}], "servers": [server]}
    return validate_catalog_data(data).entries[0]


def test_an_entry_for_your_own_app_says_what_to_set_up() -> None:
    shown = _entry(OWN_APP).to_dict()
    for key in ("auth_mode", "setup_url", "scopes", "redirect_host", "needs_secret", "notes"):
        assert shown[key] == OWN_APP[key], key
    plain = _entry({k: OWN_APP[k] for k in ("auth_mode", "setup_url", "scopes")}).to_dict()
    assert (plain["redirect_host"], plain["needs_secret"], plain["notes"]) == (
        "127.0.0.1",
        False,
        "",
    )
    assert _entry({**OWN_APP, "scopes": []}).scopes == ()


@pytest.mark.parametrize(
    "fields",
    [
        {"setup_url": ""},
        {"setup_url": "http://developer.example.org/apps"},
        {"scopes": "files.read"},
        {"scopes": ["files.read", "files.read"]},
        {"scopes": ["files read"]},
        {"redirect_host": "10.0.0.1"},
        {"needs_secret": "yes"},
        {"notes": "x" * 501},
        {"notes": 3},
        {"key_header": "Authorization"},
    ],
)
def test_a_wrong_entry_for_your_own_app_is_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="sample"):
        _entry({**OWN_APP, **fields})


def test_a_key_can_take_two_headers() -> None:
    shown = _entry(TWO_KEYS).to_dict()
    assert shown["second_key_header"] == "X-App-Key"
    assert shown["second_key_label"] == "App key" and shown["second_key_prefix"] == ""
    one = _entry({k: v for k, v in TWO_KEYS.items() if not k.startswith("second")}).to_dict()
    assert "second_key_header" not in one


@pytest.mark.parametrize(
    "fields",
    [
        {"second_key_header": "authorization"},
        {"second_key_header": "not a header"},
        {"second_key_label": ""},
        {"second_key_header": ""},
        {"second_key_prefix": "a\nb"},
        {"setup_url": "https://developer.example.org/apps"},
    ],
)
def test_a_wrong_second_header_is_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="sample"):
        _entry({**TWO_KEYS, **fields})


@pytest.mark.parametrize("name", ["setup_url", "scopes", "needs_secret", "second_key_header"])
def test_other_entries_take_none_of_these(name: str) -> None:
    with pytest.raises(ValueError, match="sample"):
        _entry({"auth_mode": "oauth", name: (OWN_APP | TWO_KEYS)[name]})
