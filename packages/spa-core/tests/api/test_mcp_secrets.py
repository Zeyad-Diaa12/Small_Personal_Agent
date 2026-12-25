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
    assert app.mcp_secrets()[sid] == {
        "env": [],
        "header": ["Authorization"],
        "signed_in": False,
        "has_app_secret": False,
    }
    handlers = RpcHandlers(app)
    shown = json.dumps([handlers._app.settings.to_dict(), app.mcp_secrets(), app.state()])
    assert "sk-very-secret" not in shown
    assert "sk-very-secret" not in (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "sk-very-secret" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        app.set_mcp_secret("no-such-server", "header", "Authorization", "x")
    with pytest.raises(ValueError):
        app.set_mcp_secret(sid, "header", "Bad Header", "x")


def test_secrets_go_with_their_server_or_one_by_one(app) -> None:
    server = app.settings.mcp_servers[0]
    app.set_mcp_secret(server.id, "header", "Authorization", "Bearer sk-very-secret")
    # A key entered but not saved in the settings yet survives other changes.
    app.set_mcp_secret(server.id, "header", "X-New", "value-1234")
    app.apply_settings(Settings.from_dict({**app.settings.to_dict(), "approval_mode": "auto"}))
    assert app.secrets.names(f"mcp/{server.id}/") == ["header/Authorization", "header/X-New"]
    app.delete_mcp_secret(server.id, "header", "X-New")
    assert app.secrets.names(f"mcp/{server.id}/") == ["header/Authorization"]
    app.apply_settings(Settings())  # the server is gone
    assert app.secrets.names("mcp/") == []


def test_plain_http_to_a_remote_host_is_refused_on_save(app) -> None:
    handlers = RpcHandlers(app)
    bad = {"mcp_servers": [{"name": "far", "url": "http://mcp.example.com/mcp"}]}
    with pytest.raises(RpcError, match="https"):
        handlers.settings_set({"settings": bad})
    good = {"mcp_servers": [{"name": "far", "url": "https://mcp.example.com/mcp"}]}
    assert handlers.settings_set({"settings": good})["mcp_servers"][0]["url"].startswith("https")


def test_old_settings_draft_cannot_restore_auto_mode(app):
    handler = RpcHandlers(app)
    handler.set_approval_mode({"mode": "auto"})
    draft = handler.settings_snapshot()
    handler.set_approval_mode({"mode": "manual"})
    draft["settings"]["user_name"] = "Local user"
    with pytest.raises(RpcError, match="changed in another window"):
        handler.settings_set(draft)
    assert app.settings.approval_mode == "manual"


def test_endpoint_changes_revoke_credentials_and_trust(app):
    draft = app.settings.to_dict()
    server = draft["mcp_servers"][0]
    server["trusted_for_auto"] = True
    app.apply_settings(Settings.from_dict(draft))
    app.set_mcp_secret(server["id"], "header", "Authorization", "Bearer fixture")
    original = app.settings.mcp_servers[0].identity()
    server["url"] = "https://other.example.com/mcp"
    app.apply_settings(Settings.from_dict(draft))
    assert app.settings.mcp_servers[0].identity() != original
    assert not app.settings.mcp_servers[0].trusted_for_auto
    assert app.secrets.names(f"mcp/{server['id']}/") == []
