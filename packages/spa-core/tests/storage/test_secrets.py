"""The secret store: what a reconnect keeps, late writes, and masking (ADR-0031, ADR-0078)."""

from __future__ import annotations

import base64
import json
from urllib.parse import quote

from spa_core.storage.secrets import MASK, SecretStore

SECRET = "sample+secret/value=1"  # noqa: S105
APP = "mcp/s-1/app/secret"


def test_a_write_happens_only_while_nothing_has_changed() -> None:
    store = SecretStore()
    store.set("mcp-poll/s-1", "one")
    store.set("mcp/s-1/oauth/x/tokens", "old")
    expected: dict[str, str | None] = {"mcp-poll/s-1": "one", "mcp/s-1/oauth/x/tokens": "old"}
    updates: dict[str, str | None] = {
        "mcp/s-1/oauth/x/tokens": "new",
        "mcp/s-1/oauth/x/expires_at": None,
    }
    assert store.replace_if(expected, updates)
    assert store.get("mcp/s-1/oauth/x/tokens") == "new"
    store.set("mcp-poll/s-1", "two")
    assert not store.replace_if(expected, {"mcp/s-1/oauth/x/tokens": "late"})
    assert store.get("mcp/s-1/oauth/x/tokens") == "new"
    store.delete("mcp/s-1/oauth/x/tokens")
    signed_out: dict[str, str | None] = {"mcp/s-1/oauth/x/tokens": "new"}
    assert not store.replace_if(signed_out, {"mcp/s-1/oauth/x/tokens": "late"})
    assert store.get("mcp/s-1/oauth/x/tokens") is None


def test_the_app_secret_stays_through_a_reconnect() -> None:
    store = SecretStore()
    store.set(APP, SECRET)
    store.set("mcp/s-1/header/X-Key", "header-value")
    store.commit_mcp("s-1", {"oauth/x/tokens": "new"}, reconnect=True)
    assert store.get(APP) == SECRET and store.get("mcp/s-1/header/X-Key") is None
    store.commit_mcp("s-1", {}, reconnect=True, keep_app_secret=False)
    assert store.get(APP) is None


def test_every_way_a_secret_is_written_is_masked() -> None:
    store = SecretStore()
    store.set(APP, SECRET)
    basic = base64.b64encode(f"sample-client:{quote(SECRET, safe='')}".encode()).decode()
    for written in (SECRET, quote(SECRET, safe=""), json.dumps({"s": SECRET}), f"Basic {basic}"):
        masked = store.mask(f"failed: {written}")
        assert MASK in masked and "secret" not in masked and basic not in masked
    assert store.mask("Basic understanding of it") == "Basic understanding of it"


def test_tokens_saved_as_json_are_masked() -> None:
    store = SecretStore()
    tokens = {"access_token": "access/value+1", "refresh_token": "refresh=value", "expires_in": 60}
    store.set("mcp/s-1/oauth/x/tokens", json.dumps(tokens))
    text = store.mask(f"{tokens['access_token']} {quote(tokens['refresh_token'], safe='')}")
    assert text == f"{MASK} {MASK}"
