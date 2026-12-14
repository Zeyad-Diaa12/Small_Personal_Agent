"""Wave 2A contracts through the local application, watch store and RPC handlers."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.server import RpcError
from spa_core.app import Application
from spa_core.config.mcp import McpServerSettings
from spa_core.integrations.mcp import McpPollingContract, McpPollingOperation
from spa_core.integrations.win32_system import FocusState, PowerStatus
from spa_core.services.sensors import NoticeGate
from spa_core.services.watch_service import WatchService
from spa_core.storage.watches import WatchStore, canonical_hash
from spa_core.tools.base import Tool, ToolFailed, object_schema, tool
from spa_model import ModelResponse, ScriptedBackend

NOW = datetime(2026, 12, 11, 12).astimezone()
Rpc = Callable[[str, dict[str, Any]], dict[str, Any]]


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Application]:
    path = tmp_path / "data"
    monkeypatch.setenv("SPA_DATA_DIR", str(path))
    application = Application(path)
    application.settings.proactivity_level = "suggest"
    application.settings.quiet_hours_enabled = False
    monkeypatch.setattr(application.watches, "_clock", lambda: NOW)
    monkeypatch.setattr(application.watches, "_power", PowerStatus)
    monkeypatch.setattr(application.watches, "_focus_busy", lambda: "")
    application.watches.gate = NoticeGate()
    monkeypatch.setattr(application, "_start_mcp", lambda: None)
    try:
        yield application
    finally:
        application.watches.stop()
        application.watch_store.close()
        application.memory.close()


@pytest.fixture
def rpc(app: Application) -> Rpc:
    return lambda method, params: app.server._handlers[method](params)


@pytest.fixture
def events(app: Application, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(app.server, "emit", lambda method, params: seen.append((method, params)))
    return seen


def _mail(app: Application) -> tuple[McpServerSettings, Tool, list[str], list[dict[str, Any]]]:
    server = McpServerSettings(name="Mail", url="https://mail.example.test/mcp")
    app.settings.mcp_servers = [server]
    payload = ['{"items": []}']
    calls: list[dict[str, Any]] = []

    def run(args: dict[str, Any]) -> str:
        calls.append(args)
        return payload[0]

    mail = tool(
        "mail__list", "List messages",
        object_schema(["mailbox"], mailbox={"type": "string"}, limit={"type": "integer"}),
        risk="unknown", run=run, source=server.name, server_identity=server.identity(),
        remote_name="list", data_egress="mail.example.test", side_effects=("external",),
    )  # fmt: skip
    app.mcp.tools = [mail]
    contract = McpPollingContract(
        server.identity(),
        "list",
        canonical_hash(mail.spec.input_schema),
        "Synthetic mail account",
    )

    def dispatch(args: dict[str, Any], authorized: Callable[[], bool]) -> Future[str]:
        result: Future[str] = Future()
        if authorized():
            result.set_result(run(args))
        else:
            result.cancel()
        return result

    app.mcp._polling_operations[mail.permission_key] = McpPollingOperation(
        contract,
        app.mcp.credential_generation(server),
        dispatch,
        lambda: True,
    )
    return server, mail, payload, calls


def _watch_params(mail: Tool, mailbox: str = "inbox") -> dict[str, Any]:
    return {"kind": "mcp", "target": {"tool": mail.name, "arguments": {"mailbox": mailbox}}}


def _notices(events: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [params for method, params in events if method == "notice.created"]


def test_granted_mcp_poll_is_audited_and_act_remains_sealed(app: Application, rpc: Rpc) -> None:
    _, mail, _, calls = _mail(app)
    app.settings.tool_approvals = {mail.permission_key: "never"}
    with pytest.raises(RpcError, match="read grant"):
        rpc("watches.create", _watch_params(mail))
    assert calls == []
    catalog = rpc("watches.mcp_tools", {})
    (tool,) = catalog["tools"]
    assert tool["key"] == mail.permission_key and tool["pollable"]
    assert tool["account"] == "Synthetic mail account" and tool["destination"] == mail.data_egress
    watch = rpc("watches.create", {**_watch_params(mail), "grant_mcp_read": True})["watch"]
    (grant,) = rpc("watches.mcp_grants", {})["grants"]
    assert set(grant) == {
        "id",
        "watch_id",
        "server_identity",
        "tool_name",
        "destination",
        "arguments",
        "created_at",
    }
    assert grant["watch_id"] == watch["id"] and grant["tool_name"] == mail.permission_key
    assert app.watches.tick(NOW) == 1 and calls == [{"mailbox": "inbox"}]
    audit = {row["kind"]: row for row in app.audit.tail()}
    assert audit["mcp_read_grant_created"]["grant_id"] == grant["id"]
    poll = audit["mcp_watch_polled"]
    assert (poll["server_identity"], poll["tool"], poll["destination"]) == (
        mail.server_identity, mail.name, "mail.example.test",
    )  # fmt: skip
    assert poll["tool_key"] == mail.permission_key
    routine = {"predicate": {"routine": [{"tool": mail.name, "args": grant["arguments"]}]}}
    assert not app.proactive.rehearse_routine(routine, {}, [])["approvable"]
    assert calls == [{"mailbox": "inbox"}]
    assert rpc("watches.revoke_mcp_grant", {"grant_id": grant["id"]}) == {"revoked": True}
    assert rpc("watches.revoke_mcp_grant", {"grant_id": grant["id"]}) == {"revoked": False}
    assert rpc("watches.mcp_grants", {}) == {"grants": []}
    described = app.watches.describe(app.watches.get(watch["id"]))
    assert described["paused_reason"] == "grant_revoked"
    assert app.watches.tick(NOW + timedelta(hours=1)) == 0
    assert any(e["kind"] == "mcp_read_grant_revoked" for e in app.audit.tail())


def test_grants_match_schema_and_canonical_arguments(app: Application, rpc: Rpc) -> None:
    _, mail, _, calls = _mail(app)
    args = {"mailbox": "inbox", "limit": 4}
    request = {"tool": mail.name, "arguments": args}
    with pytest.raises(RpcError, match="reviewed MCP automation"):
        rpc("watches.grant_mcp_read", request)
    with pytest.raises(RpcError, match="read grant"):
        rpc("watches.create", _watch_params(mail, "archive"))
    watch = rpc("watches.create", {
        "kind": "mcp", "grant_mcp_read": True,
        "target": {"tool": mail.name, "arguments": dict(reversed(list(args.items())))},
    })["watch"]  # fmt: skip
    assert app.watches.tick(NOW) == 1 and calls == [args]
    schema = {**mail.spec.input_schema, "description": "Changed"}
    mail.spec = replace(mail.spec, input_schema=schema)
    assert not rpc("watches.test", {"watch_id": watch["id"]})["ok"]
    assert calls == [args]
    assert rpc("watches.mcp_grants", {}) == {"grants": []}
    assert app.watch_store.get_state(watch["id"])["paused_reason"] == "grant_revoked"  # type: ignore[index]
    assert any(e["kind"] == "mcp_read_grant_invalidated" for e in app.audit.tail())


@pytest.mark.parametrize("change", ["disabled", "removed", "identity"])
def test_server_settings_revoke_grants(app: Application, rpc: Rpc, change: str) -> None:
    server, mail, _, calls = _mail(app)
    watch = rpc("watches.create", {**_watch_params(mail), "grant_mcp_read": True})["watch"]
    servers = {
        "disabled": [replace(server, enabled=False)],
        "removed": [],
        "identity": [replace(server, url="https://other.example.test/mcp")],
    }
    app.apply_settings(replace(app.settings, mcp_servers=servers[change]))
    assert rpc("watches.mcp_grants", {}) == {"grants": []}
    assert app.watches.describe(app.watches.get(watch["id"]))["paused_reason"] == "grant_revoked"
    assert app.watches.tick(NOW) == 0 and calls == []
    assert any(e["kind"] == "mcp_read_grant_invalidated" for e in app.audit.tail())


def test_approval_is_atomic_and_rejects_stale_mcp_bindings(app: Application, rpc: Rpc) -> None:
    _, mail, _, _ = _mail(app)
    watch = rpc("watches.create", {**_watch_params(mail), "status": "proposed"})["watch"]
    assert watch["status"] == "proposed" and app.watches.tick(NOW) == 0
    approval = {
        "watch_id": watch["id"],
        "level": "notice",
        "review_token": watch["review_token"],
        "mcp_binding": watch["mcp_approval"]["binding"],
    }
    changed = rpc("watches.update", {**_watch_params(mail, "other"), "watch_id": watch["id"]})
    assert changed["watch"]["status"] == "proposed"
    assert rpc("watches.mcp_grants", {}) == {"grants": []}
    with pytest.raises(RpcError, match="changed"):
        rpc("proactive.approve_proposal", approval)
    assert rpc("watches.mcp_grants", {}) == {"grants": []}
    latest = changed["watch"]
    reply = rpc(
        "proactive.approve_proposal",
        {
            **approval,
            "review_token": latest["review_token"],
            "mcp_binding": latest["mcp_approval"]["binding"],
        },
    )
    assert reply["watch"]["status"] == "active"
    (grant,) = rpc("watches.mcp_grants", {})["grants"]
    assert grant["watch_id"] == watch["id"] and grant["arguments"] == {"mailbox": "other"}


def test_grants_reject_placeholders_invalid_schema_and_cua(app: Application, rpc: Rpc) -> None:
    _, mail, _, calls = _mail(app)
    request = _watch_params(mail)
    with pytest.raises(RpcError, match="placeholders"):
        rpc("watches.create", {"kind": "mcp", "grant_mcp_read": True, "target": {
            "tool": mail.name, "arguments": {"mailbox": "inbox", "extra": [{"value": "{item_id}"}]},
        },
        })  # fmt: skip
    with pytest.raises(RpcError, match="Invalid arguments"):
        rpc("watches.create", {"kind": "mcp", "grant_mcp_read": True, "target": {
            "tool": mail.name, "arguments": {"mailbox": 4},
        }})  # fmt: skip
    with pytest.raises(RpcError, match="positive number"):
        rpc("watches.create", {**_watch_params(mail), "grant_mcp_read": True, "interval_s": -1})
    cua = replace(mail, source="computer")
    app.mcp.tools = [cua]
    assert rpc("watches.mcp_tools", {}) == {"tools": []}
    with pytest.raises(RpcError):
        rpc("watches.create", {**request, "grant_mcp_read": True})
    assert rpc("watches.mcp_grants", {}) == {"grants": []} and calls == []


def test_propose_watch_uses_only_the_users_words_when_tainted(
    app: Application, tmp_path: Path, events: list[tuple[str, dict[str, Any]]]
) -> None:
    work = tmp_path / "reports"
    work.mkdir()
    app.settings.allowed_folders = [str(work)]
    propose = app.tools.by_name()["propose_watch"]
    assert (
        propose.risk == "reversible" and "watches" in propose.side_effects and propose.offered("")
    )
    args = {
        "name": "Report files", "kind": "folder", "target": {"path": str(work), "glob": "*.pdf"},
    }  # fmt: skip
    app.agent._session.tainted = True
    app.agent._session.said = ["Watch my folders"]
    with pytest.raises(ToolFailed, match="type the watch target"):
        propose.run(args)
    app.agent._session.said.append("Watch reports")
    with pytest.raises(ToolFailed, match="filters"):
        propose.run(args)
    assert app.watch_store.list_watches() == []
    app.agent._session.said.append(f"Watch {work} and match *.pdf")
    result = json.loads(propose.run({**args, "status": "active", "grant_mcp_read": True}))
    assert result["status"] == "proposed" and result["egress"] is None
    watch = app.watches.get(result["watch_id"])
    assert watch["status"] == "proposed" and app.watches.tick(NOW) == 0
    assert ("watch.proposed", {"watch": app.watches.describe(watch)}) in events
    assert any(method == "inbox.changed" for method, _ in events)
    assert any(e["kind"] == "watch_proposed_by_chat" for e in app.audit.tail())
    _, mail, _, _ = _mail(app)
    app.agent._session.said = [f"Watch {mail.name} for invoices"]
    with pytest.raises(ToolFailed, match="type the watch target"):
        propose.run({**_watch_params(mail), "name": "Mail", "predicate": {"contains": "invoices"}})
    app.agent._session.said = [f"Watch {mail.name} inbox for invoices"]
    proposal = json.loads(propose.run({
        **_watch_params(mail), "name": "Mail", "predicate": {"contains": "invoices"},
    }))  # fmt: skip
    assert proposal["egress"]["destination"] == "mail.example.test"
    assert app.watch_store.list_read_grants() == []


def _quiet(app: Application) -> None:
    app.settings.quiet_hours_enabled = True
    app.settings.quiet_hours_start = "11:00"
    app.settings.quiet_hours_end = "13:00"


def _reminder(rpc: Rpc, *, urgent: bool = False, **target: Any) -> dict[str, Any]:
    return rpc("watches.create", {
        "name": "Check back", "kind": "time", "target": target, "predicate": {"urgent": urgent},
    })["watch"]  # fmt: skip


def test_one_shot_survives_restart_and_reappears_once_when_free(
    app: Application, rpc: Rpc, events: list[tuple[str, dict[str, Any]]]
) -> None:
    watch = _reminder(rpc, in_minutes=1)
    assert watch["target"]["at"] == (NOW + timedelta(minutes=1)).isoformat()
    assert "in_minutes" not in watch["target"]
    app.watches.tick(NOW)
    assert not _notices(events)
    busy = True
    store = WatchStore(app.folder / "watches.db")
    service = WatchService(
        store, settings=lambda: app.settings, emit=lambda m, p: events.append((m, p)),
        audit=app.audit, power=PowerStatus, focus=lambda: FocusState(busy, "fullscreen"),
    )  # fmt: skip
    try:
        assert service.tick(NOW + timedelta(minutes=1)) == 1
        first = _notices(events)[0]
        item_id = first["item"]["id"]
        assert first["interrupt"] is False and first["item"]["evidence"]["one_shot"] is True
        assert service.describe(watch)["paused_reason"] == "completed"
        assert store.pending_interrupts()[0]["id"] == item_id
        busy = False
        assert service.tick(NOW + timedelta(minutes=2)) == 0
        second = _notices(events)[1]
        assert second["item"]["id"] == item_id and second["interrupt"] is True
        assert store.pending_interrupts() == []
        service.tick(NOW + timedelta(hours=1))
        assert len(_notices(events)) == 2 and len(store.list_inbox()) == 1
    finally:
        store.close()


def test_urgent_reminder_ignores_cooldown_budget_and_quiet(
    app: Application, rpc: Rpc, events: list[tuple[str, dict[str, Any]]]
) -> None:
    _quiet(app)
    app.watches.gate = NoticeGate(daily_interrupts=1)
    gate = app.watches.gate
    gate.delivered(gate.decide({}, "earlier", now=NOW), NOW)
    urgent = _reminder(rpc, urgent=True, at=NOW.isoformat())
    _reminder(rpc, at=NOW.isoformat())
    app.watch_store.update_state(urgent["id"], last_notified_at=NOW.isoformat())
    app.watches.tick(NOW)
    assert sorted((p["item"]["urgency"], p["interrupt"]) for p in _notices(events)) == [
        ("normal", False), ("urgent", True),
    ]  # fmt: skip
    assert gate.interrupts_today(NOW) == 1
    app.watches.tick(NOW + timedelta(hours=1))
    assert len(_notices(events)) == 3 and _notices(events)[-1]["interrupt"] is True


def test_quiet_items_release_as_one_bundle_and_metrics_stay_local(
    app: Application, rpc: Rpc, events: list[tuple[str, dict[str, Any]]]
) -> None:
    _quiet(app)
    _, mail, payload, _ = _mail(app)
    watch = rpc("watches.create", {**_watch_params(mail), "grant_mcp_read": True})["watch"]
    app.watches.tick(NOW)
    for step in (1, 2, 3):
        payload[0] = json.dumps({"items": [{"id": step, "subject": f"Message {step}"}]})
        app.watches.tick(NOW + timedelta(minutes=15 * step))
    assert len(_notices(events)) == 3 and not any(p["interrupt"] for p in _notices(events))
    app.watches.tick(NOW + timedelta(hours=1))
    bundle = _notices(events)[-1]
    assert len(_notices(events)) == 4 and bundle["interrupt"] is False
    assert bundle["unread_count"] == 3 and bundle["item"]["bundled_count"] == 3
    assert bundle["item"]["bundled"] is True and bundle["item"]["source_kind"] == "spa"
    assert bundle["item"]["hud_title"] == "3 updates while you were away"
    app.watches.tick(NOW + timedelta(hours=1, minutes=1))
    assert len(_notices(events)) == 4
    first, second, third = [i["id"] for i in rpc("proactive.inbox", {})["items"]]
    rpc("proactive.open", {"item_id": first})
    rpc("proactive.open", {"item_id": first})
    rpc("proactive.dismiss", {"item_id": second})
    rpc("proactive.snooze", {"item_id": third, "minutes": 60})
    assert app.watches.describe(watch)["metrics"] == {"opens": 2, "dismissals": 1, "snoozes": 1}


def test_mcp_hud_uses_metadata_and_digest_runs_only_on_explicit_warm_click(
    app: Application,
    rpc: Rpc,
    monkeypatch: pytest.MonkeyPatch,
    events: list[tuple[str, dict[str, Any]]],
) -> None:
    _, mail, payload, _ = _mail(app)
    requests: list[Any] = []

    class Backend(ScriptedBackend):
        def abort(self) -> None:
            pass

    def reply(messages: Any, tools: Any) -> ModelResponse:
        assert tools == []
        requests.append(messages)
        return ModelResponse.of_text("Warm digest")

    ready = True
    battery = False
    backend = Backend(reply)
    monkeypatch.setattr(app.proactive, "_backend", lambda: backend)
    monkeypatch.setattr(app.proactive, "_local_ready", lambda: ready)
    monkeypatch.setattr(app.proactive, "_on_battery", lambda: battery)
    monkeypatch.setattr(app.arbiter, "_is_ready", lambda: ready)

    def must_not_wake(*args: Any) -> bool:
        pytest.fail("Inbox summarization woke the model")

    monkeypatch.setattr(app.arbiter, "_warm_up", must_not_wake)
    rpc("watches.create", {**_watch_params(mail), "grant_mcp_read": True, "level": "suggest"})
    app.watches.tick(NOW)
    payload[0] = json.dumps({"items": [{
        "id": 1, "from": "Dana", "subject": "Schedule", "text": "Private email body",
    }]})  # fmt: skip
    app.watches.tick(NOW + timedelta(minutes=15))
    assert requests == []
    item = _notices(events)[0]["item"]
    assert item["hud_title"] == item["title"] == "mail__list has 1 new item"
    assert item["hud_subtitle"] == "MCP Mail · Dana · Schedule"
    assert "Private email body" not in json.dumps(item)
    assert "evidence" not in item and "summary" not in item
    assert "Private email body" not in json.dumps(rpc("proactive.inbox", {}))
    params = {"item_id": item["id"]}
    ready = False
    assert rpc("proactive.summarize", params) == {
        "summarized": False,
        "summary": "",
        "why": "Local model is in standby or busy.",
    }
    ready, battery = True, True
    assert rpc("proactive.summarize", params)["summarized"] is False
    assert requests == []
    battery = False
    assert rpc("proactive.summarize", params) == {
        "summarized": True,
        "summary": "Warm digest",
        "why": "",
    }
    assert len(requests) == 1
    assert "Warm digest" not in json.dumps(rpc("proactive.inbox", {}))


def test_new_watch_store_columns_migrate_existing_watches_and_notices(tmp_path: Path) -> None:
    path = tmp_path / "watches.db"
    store = WatchStore(path)
    watch = store.create_watch(
        name="Old reminder", kind="time", target={"every_s": 60}, predicate={}, interval_s=60,
        status="active", level="notice",
    )  # fmt: skip
    old = store.commit_check(watch["id"], watch["revision"], state={"cursor": 1}, item={
        "fingerprint": "old-item", "title": "Old reminder", "summary": "Old text",
        "source_label": "Timer",
    })  # fmt: skip
    assert old is not None
    store.close()
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("DROP TRIGGER revoke_deleted_mcp_watch_grant")
            db.execute("DROP TABLE mcp_read_grants")
            db.execute("ALTER TABLE watch_state DROP COLUMN opens")
            db.execute("ALTER TABLE watch_state DROP COLUMN dismissals")
            db.execute("ALTER TABLE watch_state DROP COLUMN snoozes")
            db.execute("ALTER TABLE proactive_items DROP COLUMN pending_interrupt")
            db.execute("ALTER TABLE proactive_items DROP COLUMN held_quiet")
    finally:
        db.close()
    store = WatchStore(path)
    try:
        item = store.get_item(old["id"])
        state = store.get_state(watch["id"])
        assert item and item["summary"] == "Old text" and item["held_quiet"] == 0
        assert state and state["cursor"] == 1 and state["opens"] == state["dismissals"] == 0
        assert store.list_read_grants() == [] and store.pending_interrupts() == []
        assert store.mark_opened(item["id"], "test-chat")
        assert (store.get_state(watch["id"]) or {})["opens"] == 1
    finally:
        store.close()


def test_a_repeating_reminder_is_proposed_in_plain_words_and_checked_on_time(
    app: Application, rpc: Rpc, events: list[tuple[str, dict[str, Any]]]
) -> None:
    propose = app.tools.by_name()["propose_watch"]
    target_help = propose.spec.input_schema["properties"]["target"]["description"]
    assert "every_minutes" in target_help and "in_minutes" in target_help
    result = json.loads(propose.run({
        "name": "Stretch", "kind": "time", "target": {"every_minutes": 1}, "interval_s": 3600,
    }))  # fmt: skip
    watch = app.watches.get(result["watch_id"])
    assert watch["target"] == {"every_s": 60, "label": "Stretch"}
    assert watch["interval_s"] == 60  # never checked less often than it repeats
    assert result["schedule"] == "Repeats every 1 minute."
    assert "Repeats every 1 minute." in result["message"]
    rpc(
        "proactive.approve_proposal",
        {"watch_id": watch["id"], "review_token": app.watches.describe(watch)["review_token"]},
    )
    app.watches.tick(NOW)
    assert app.watches.tick(NOW + timedelta(minutes=1)) == 1
    assert _notices(events)
    _quiet(app)
    described = app.watches.describe(app.watches.get(watch["id"]))
    assert "Quiet hours (11:00 to 13:00)" in described["schedule"]
    with pytest.raises(RpcError, match="on its own"):
        _reminder(rpc, every_minutes=5, in_minutes=5)
