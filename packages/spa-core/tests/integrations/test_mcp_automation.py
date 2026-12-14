"""Read contracts and consent exercised through the real loopback MCP transport."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.server import RpcError
from spa_core.app import Application
from spa_core.config import McpServerSettings
from spa_core.integrations.mcp import McpFeed, McpPollingContract
from spa_core.integrations.win32_system import PowerStatus
from spa_core.storage.watches import canonical_hash

NOW = datetime(2026, 12, 12, 12, tzinfo=UTC)


def _write_feed(root: Path, initial: list[dict[str, Any]], later: list[dict[str, Any]]) -> None:
    (root / "feed.json").write_text(json.dumps({
        "": {"updates": initial, "next": "second"}, "second": {"updates": later},
    }), encoding="utf-8")  # fmt: skip


@pytest.fixture
def connector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Application]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    _write_feed(tmp_path, [], [])
    data = tmp_path / "app-data"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    app = Application(data)
    app.settings.proactivity_level = "suggest"
    app.settings.quiet_hours_enabled = False
    app.settings.mcp_servers = [
        McpServerSettings(name="Fixture", url=f"http://127.0.0.1:{port}/mcp")
    ]
    monkeypatch.setattr(app.watches, "_power", PowerStatus)
    monkeypatch.setattr(app.watches, "_focus_busy", lambda: "")
    monkeypatch.setattr(app, "_start_mcp", lambda: None)
    process = subprocess.Popen(  # noqa: S603 - repo fixture, temp directory and loopback port
        [
            sys.executable,
            str(Path(__file__).with_name("watch_mcp_server.py")),
            str(tmp_path),
            str(port),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                pytest.fail("The synthetic loopback connector stopped early.")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.03)
        else:
            pytest.fail("The synthetic loopback connector did not start.")
        app.mcp.start(app.settings.mcp_servers)
        yield app
    finally:
        app.mcp.stop()
        app.watches.stop()
        app.watch_store.close()
        app.memory.close()
        process.terminate()
        process.wait(timeout=5)


def _register_read(app: Application) -> str:
    selected = next(tool for tool in app.mcp.tools if tool.remote_name == "read_feed")
    contract = McpPollingContract(
        selected.server_identity,
        selected.remote_name,
        canonical_hash(selected.spec.input_schema),
        "Synthetic account",
        McpFeed(
            items="updates",
            item_id="messageKey",
            thread_id="topicKey",
            sender="author.display",
            subject="headline",
            priority="attributes.rank",
            mentioned="attributes.mentionsMe",
            preview="privateText",
            cursor_field="next",
            cursor_argument="cursor",
        ),
    )
    app.mcp._polling_contracts[(selected.server_identity, selected.remote_name)] = contract
    app.mcp.start(app.settings.mcp_servers)
    return selected.permission_key


def _rpc(app: Application, method: str, params: dict[str, Any]) -> Any:
    return app.server._handlers[method](params)


def _create(app: Application, tool: str, **params: Any) -> dict[str, Any]:
    return _rpc(
        app,
        "watches.create",
        {
            "kind": "mcp",
            "target": {"tool": tool, "arguments": {"mailbox": "alerts"}},
            **params,
        },
    )["watch"]


def _approve(app: Application, watch: dict[str, Any], **params: Any) -> Any:
    return _rpc(
        app,
        "proactive.approve_proposal",
        {
            "watch_id": watch["id"],
            "review_token": watch["review_token"],
            "level": watch["level"],
            "mcp_binding": watch["mcp_approval"]["binding"],
            **params,
        },
    )


def test_consent_is_atomic_and_scoped_to_one_watch(connector: Application, tmp_path: Path) -> None:
    app = connector
    tools = _rpc(app, "watches.mcp_tools", {})["tools"]
    assert tools and all(not tool["pollable"] for tool in tools)
    write = next(tool["key"] for tool in tools if tool["name"].endswith("edit_records"))
    with pytest.raises(RpcError, match="foreground only"):
        _rpc(
            app,
            "watches.create",
            {
                "kind": "mcp",
                "target": {"tool": write},
                "grant_mcp_read": True,
            },
        )
    assert not (tmp_path / "write-called").exists()
    assert not (tmp_path / "reads").exists()
    read = _register_read(app)
    watch = _create(app, read, status="proposed")
    assert watch["mcp_approval"]["account"] == "Synthetic account"
    with pytest.raises(RpcError, match="scope changed"):
        _approve(app, watch, mcp_binding="stale-arguments")
    with pytest.raises(RpcError, match="read grant"):
        _create(app, read)
    assert app.watch_store.list_read_grants() == []
    assert _approve(app, watch)["watch"]["status"] == "active"
    duplicate = _create(app, read, grant_mcp_read=True)
    assert app.watches.tick(NOW) == 2
    assert len((tmp_path / "reads").read_text(encoding="utf-8").splitlines()) == 4
    assert app.watch_store.delete_watch(watch["id"])
    (grant,) = app.watch_store.list_read_grants()
    assert grant["watch_id"] == duplicate["id"]
    app.mcp_sign_out(app.settings.mcp_servers[0].id)
    assert app.watch_store.list_read_grants() == []
    assert app.watches.tick(NOW + timedelta(hours=1)) == 0


def test_edit_keeps_original_grant_until_review(connector: Application) -> None:
    app = connector
    original = _create(app, _register_read(app), grant_mcp_read=True)
    [first] = app.watch_store.list_read_grants()
    edit = {
        "watch_id": original["id"],
        "expected_version": original["version"],
        "review_mcp": True,
        "predicate": {"importance": {"mentioned": True}},
    }
    draft = _rpc(app, "watches.update", edit)["watch"]
    assert draft["before"]["id"] == original["id"]
    assert app.watch_store.list_read_grants() == [first]
    with pytest.raises(RpcError):
        _approve(app, draft, mcp_binding="stale")
    assert app.watch_store.list_read_grants() == [first]
    changed = _approve(app, draft)["watch"]
    assert changed["id"] == original["id"] and changed["predicate"] == edit["predicate"]
    [second] = app.watch_store.list_read_grants()
    assert second["watch_id"] == original["id"] and second["id"] != first["id"]
    assert app.watch_store.get_watch(draft["id"]) is None


def test_structured_pages_detect_importance_with_metadata_only_notifications(
    connector: Application,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = connector
    read = _register_read(app)
    watch = _create(
        app,
        read,
        grant_mcp_read=True,
        level="suggest",
        predicate={
            "importance": {"mentioned": True},
            "match_any": ["schedule", "update"],
        },
    )
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(
        app.server, "emit", lambda m, p: seen.append(p) if m == "notice.created" else None
    )
    message = {
        "messageKey": "existing",
        "topicKey": "thread",
        "author": {"display": "Project lead"},
        "headline": "Schedule",
        "privateText": "PRIVATE EXCERPT",
        "attributes": {"mentionsMe": False},
    }
    _write_feed(tmp_path, [message], [message])
    assert app.watches.tick(NOW) == 1 and seen == []
    important = {**message, "attributes": {"mentionsMe": True}}
    arrival = {**important, "messageKey": "new", "headline": "Project update"}
    _write_feed(tmp_path, [important], [arrival, important])
    app.watches.tick(NOW + timedelta(minutes=15))
    (event,) = seen
    ids = [event["item"]["id"]]
    assert _rpc(app, "proactive.presented", {"item_ids": ids})["presented"] == ids
    assert event["item"]["invitation"] and event["interrupt"]
    assert event["item"]["count"] == 2 and "Project lead" in event["item"]["hud_subtitle"]
    assert "PRIVATE EXCERPT" not in json.dumps(event)
    assert "PRIVATE EXCERPT" not in json.dumps(_rpc(app, "proactive.inbox", {}))
    (stored,) = app.watch_store.list_inbox(watch_id=watch["id"])
    assert stored["evidence"]["thread_count"] == 1
    assert "PRIVATE EXCERPT" in stored["evidence"]["excerpt"]
    _write_feed(tmp_path, [arrival, important], [important])
    app.watches.tick(NOW + timedelta(minutes=30))
    assert len(seen) == 1


def test_revocation_discards_the_result_of_an_inflight_read(
    connector: Application,
    tmp_path: Path,
) -> None:
    app = connector
    watch = _create(app, _register_read(app), grant_mcp_read=True)
    app.watches.tick(NOW)
    _write_feed(tmp_path, [{"messageKey": "new", "headline": "Late"}], [])
    blocked = tmp_path / "blocked"
    blocked.touch()
    (grant,) = app.watch_store.list_read_grants()
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(app.watches.tick, NOW + timedelta(minutes=15))
        try:
            for _ in range(100):
                if len((tmp_path / "reads").read_text(encoding="utf-8").splitlines()) == 3:
                    break
                time.sleep(0.02)
            else:
                pytest.fail("The synthetic read did not dispatch.")
            assert app.watches.revoke_mcp_grant(grant["id"])
        finally:
            blocked.unlink(missing_ok=True)
        future.result(timeout=5)
    assert app.watch_store.list_inbox(watch_id=watch["id"]) == []
    assert len((tmp_path / "reads").read_text(encoding="utf-8").splitlines()) == 3


@pytest.mark.parametrize("during", [False, True])
def test_schema_changes_revoke_the_grant_without_resending(
    connector: Application,
    tmp_path: Path,
    during: bool,
) -> None:
    app = connector
    watch = _create(app, _register_read(app), grant_mcp_read=True)
    assert app.watches.tick(NOW) == 1
    flag = "changed_during_call" if during else "changed_schema"
    (tmp_path / flag).touch()
    assert app.watches.tick(NOW + timedelta(minutes=15)) == 1
    assert app.watch_store.list_read_grants() == []
    assert len((tmp_path / "reads").read_text(encoding="utf-8").splitlines()) == 2 + int(during)
    assert app.watch_store.list_inbox(watch_id=watch["id"]) == []
