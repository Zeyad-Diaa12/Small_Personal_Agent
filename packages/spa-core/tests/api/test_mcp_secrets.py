"""MCP keys through the companion's methods: values go in and never come back (ADR-0031)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import RpcError
from spa_core.config import McpServerSettings, Settings
from spa_core.storage.secrets import SecretStore


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    application = Application(tmp_path)
    application.secrets = application.mcp.secrets = SecretStore()
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    server = McpServerSettings(
        name="notes", url="https://mcp.example.com/mcp", header_keys=["Authorization"],
        enabled=False,
    )  # fmt: skip
    application.apply_settings(Settings(mcp_servers=[server]))
    return application


def test_values_go_in_and_only_their_names_come_back(app, tmp_path: Path) -> None:
    sid = app.settings.mcp_servers[0].id
    app.set_mcp_secret(sid, "header", "Authorization", "Bearer sk-very-secret")
    assert app.mcp_secrets()[sid] == {"env": [], "header": ["Authorization"], "signed_in": False}
    handlers = RpcHandlers(app)
    shown = json.dumps([handlers._app.settings.to_dict(), app.mcp_secrets(), app.state()])
    assert "sk-very-secret" not in shown
    assert "sk-very-secret" not in (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "sk-very-secret" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        app.set_mcp_secret("no-such-server", "header", "Authorization", "x")
    with pytest.raises(ValueError):
        app.set_mcp_secret(sid, "header", "Bad Header", "x")


def test_secrets_of_removed_servers_and_keys_are_deleted(app) -> None:
    server = app.settings.mcp_servers[0]
    app.set_mcp_secret(server.id, "header", "Authorization", "Bearer sk-very-secret")
    app.secrets.set(f"mcp/{server.id}/oauth/tokens", "{}")
    kept = Settings.from_dict(app.settings.to_dict())
    kept.mcp_servers[0].header_keys = []
    app.apply_settings(kept)
    assert app.secrets.names(f"mcp/{server.id}/") == ["oauth/tokens"]
    app.apply_settings(Settings())
    assert app.secrets.names("mcp/") == []


def test_plain_http_to_a_remote_host_is_refused_on_save(app) -> None:
    handlers = RpcHandlers(app)
    bad = {"mcp_servers": [{"name": "far", "url": "http://mcp.example.com/mcp"}]}
    with pytest.raises(RpcError, match="https"):
        handlers.settings_set({"settings": bad})
    good = {"mcp_servers": [{"name": "far", "url": "https://mcp.example.com/mcp"}]}
    assert handlers.settings_set({"settings": good})["mcp_servers"][0]["url"].startswith("https")
