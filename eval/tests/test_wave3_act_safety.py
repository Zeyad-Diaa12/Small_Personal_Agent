"""Blocking offline gates for approving and running Act routines (ADR-0061, ADR-0064)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.agent import proactive
from spa_core.api.server import RpcError
from spa_core.app import Application
from spa_core.storage.skills import new_skill_text
from spa_core.tools.base import object_schema, text_param, tool


@pytest.fixture
def spa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Application]:
    data = tmp_path / "spa"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    app = Application(data)
    (tmp_path / "work").mkdir()
    app.settings = replace(
        app.settings, allowed_folders=[str(tmp_path / "work")], proactivity_level="act"
    )
    try:
        yield app
    finally:
        app.watches.stop()
        app.memory.close()
        app.watch_store.close()


def _rpc(spa: Application, method: str, **params: Any) -> dict[str, Any]:
    return spa.server._handlers[method](params)


def _folder(spa: Application) -> Path:
    return Path(spa.settings.allowed_folders[0])


def _watch(spa: Application) -> dict[str, Any]:
    return _rpc(spa, "watches.create", kind="folder", level="suggest", name="Filing",
                target={"path": str(_folder(spa))})["watch"]  # fmt: skip


def _move(source: Path | str, destination: Path) -> dict[str, Any]:
    return {"tool": "move_file", "args": {"source": str(source), "destination": str(destination)}}


def _write(path: Path, content: str = "note") -> dict[str, Any]:
    return {"tool": "write_file", "args": {"path": str(path), "content": content}}


def _save(spa: Application, watch: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    return _rpc(spa, "watches.save_routine", watch_id=watch["id"], steps=steps)


def _approval(spa: Application, rehearsal: dict[str, Any]) -> dict[str, Any]:
    return _rpc(spa, "proactive.approve_proposal", level="act", confirm=True,
                watch_id=rehearsal["watch_id"], revision=rehearsal["revision"],
                dry_run_hash=rehearsal["dry_run_hash"])["watch"]  # fmt: skip


def _approved(spa: Application, steps: list[dict[str, Any]]) -> dict[str, Any]:
    saved = _save(spa, _watch(spa), steps)
    assert saved["rehearsal"]["approvable"], saved
    return _approval(spa, saved["rehearsal"])


def _event(
    spa: Application, watch: dict[str, Any], evidence: dict[str, Any], fingerprint: str = "event"
) -> dict[str, Any]:
    row = spa.watch_store.commit_check(
        watch["id"], watch["revision"], state={},
        item={"fingerprint": fingerprint, "title": "Changed", "summary": "New change",
              "source_label": "Folder", "evidence": evidence},
        act_triggers=[(fingerprint, evidence)] if watch["level"] == "act" else None,
    )  # fmt: skip
    assert row is not None
    return row


def _stopped(spa: Application) -> dict[str, Any]:
    return next(item for item in _rpc(spa, "proactive.inbox")["items"]
                if item["evidence"].get("outcome") == "stopped midway")  # fmt: skip


def _after_move(
    spa: Application, monkeypatch: pytest.MonkeyPatch, callback: Callable[[], None]
) -> None:
    tools = spa.proactive._tools()
    original = next(t for t in tools if t.name == "move_file")

    def run(args: dict[str, Any]) -> str:
        result = original.run(args)
        callback()
        return result

    monkeypatch.setattr(spa.proactive, "_tools", lambda: [
        replace(t, run=run) if t is original else t for t in tools
    ])  # fmt: skip


def test_busy_act_defers_then_runs_once_without_an_orphan_chat(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    filed = folder / "filed"
    filed.mkdir()
    approved = _approved(spa, [_move("{path}", filed)])
    source = folder / "real.pdf"
    source.write_text("document", encoding="utf-8")
    from spa_core.shared.paths import file_version

    _event(spa, approved, {"path": str(source), "source_version": file_version(source.stat())})
    busy = True
    results = []
    monkeypatch.setattr(spa.proactive, "_agent_busy", lambda: busy)

    def deliver(watch: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        result = spa.proactive.act(watch, item)
        results.append(result)
        return result

    monkeypatch.setattr(spa.watches, "_on_item", deliver)
    chats_before = len(spa.chats.list()["chats"])
    spa.watches.tick()
    assert len(results) == 1 and results[0]["deferred"]
    assert len(spa.chats.list()["chats"]) == chats_before
    assert source.is_file() and len(spa.watch_store.pending_act(8)) == 1
    busy = False
    spa.watches.tick()
    spa.watches.tick()
    assert len(results) == 2 and results[1]["ok"]
    assert len(spa.chats.list()["chats"]) == chats_before + 1
    assert (filed / source.name).read_text(encoding="utf-8") == "document"
    assert not source.exists() and spa.watch_store.pending_act(8) == []


@pytest.mark.parametrize("interruption", ["stop", "folders", "policy"])
def test_live_stop_and_permission_changes_halt_before_the_next_step(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
    interruption: str,
) -> None:
    folder = _folder(spa)
    first, moved, skipped = (folder / name for name in ("a.pdf", "filed.pdf", "skip.txt"))
    first.write_text("document", encoding="utf-8")
    watch = _approved(spa, [_move(first, moved), _write(skipped)])

    def interrupt() -> None:
        if interruption == "stop":
            spa.kill_switch()
        elif interruption == "folders":
            spa.settings = replace(spa.settings, allowed_folders=[])
        else:
            spa.settings = replace(spa.settings, tool_approvals={"write_file": "never"})

    _after_move(spa, monkeypatch, interrupt)
    result = spa.proactive.act(watch, _event(spa, watch, {}))
    assert not result["ok"] and result["failed_step"] == 1
    assert moved.is_file() and not skipped.exists()
    stopped = _stopped(spa)
    assert stopped["undo_key"] == result["undo_key"]
    assert stopped["evidence"]["steps_completed"] == ["move_file"]
    assert stopped["evidence"]["changes"] == [
        {"kind": "moved", "path": str(first), "to": str(moved), "folder": False},
    ]


@pytest.mark.parametrize("create_first", [False, True])
def test_collision_after_partial_write_preserves_destination_and_allows_undo(
    spa: Application,
    create_first: bool,
) -> None:
    folder = _folder(spa)
    source, filed, next_file, collision = (
        folder / name for name in ("a.pdf", "filed.pdf", "b.pdf", "taken.pdf")
    )
    source.write_text("first", encoding="utf-8")
    next_file.write_text("second", encoding="utf-8")
    first = _write(filed, "first") if create_first else _move(source, filed)
    watch = _approved(spa, [first, _move(next_file, collision)])
    collision.write_text("keep", encoding="utf-8")
    result = spa.proactive.act(watch, _event(spa, watch, {}))
    assert not result["ok"] and result["failed_step"] == 1
    assert filed.read_text(encoding="utf-8") == "first"
    stopped = _stopped(spa)
    assert stopped["undo_key"] == result["undo_key"]
    assert len(stopped["evidence"]["changes"]) == 1
    undo = spa.task_undo.undo(stopped["undo_key"], stopped["chat_id"])
    assert undo["undone"] == 1 and undo["remaining"] == 0
    assert not filed.exists() and source.read_text(encoding="utf-8") == "first"
    assert next_file.read_text(encoding="utf-8") == "second"
    assert collision.read_text(encoding="utf-8") == "keep"


def test_act_rejects_stale_revisions_changed_steps_and_unreviewed_hashes(spa: Application) -> None:
    folder = _folder(spa)
    original = _save(spa, _watch(spa), [_write(folder / "a.txt")])
    preview = original["rehearsal"]
    with pytest.raises(RpcError, match="dry run changed"):
        _approval(spa, {**preview, "dry_run_hash": "stale"})
    with pytest.raises(RpcError, match="dry run changed"):
        _rpc(spa, "proactive.approve_proposal", watch_id=preview["watch_id"], level="act",
             confirm=True, revision=preview["revision"])  # fmt: skip
    changed = _save(spa, original["watch"], [_write(folder / "b.txt")])
    with pytest.raises(RpcError, match="watch changed"):
        _approval(spa, preview)
    watch = _approval(spa, changed["rehearsal"])
    item = _event(spa, watch, {})
    for stale in (
        {**watch, "approved_dry_run_hash": "wrong"},
        {**watch, "predicate": {"routine": [_write(folder / "forged.txt")]}},
        {**watch, "revision": watch["revision"] - 1},
    ):
        assert not spa.proactive.act(stale, item)["ran"]
    assert not spa.proactive.act(watch, {**item, "watch_revision": watch["revision"] - 1})["ran"]
    saved = _save(spa, watch, watch["predicate"]["routine"])["watch"]
    assert saved["level"] == "suggest" and saved["revision"] > watch["revision"]
    assert not spa.proactive.act(watch, item)["ran"]
    assert list(folder.iterdir()) == []


def test_cross_volume_move_is_rejected_in_rehearsal_and_at_runtime(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    source, destination = folder / "a.pdf", folder / "volume" / "a.pdf"
    destination.parent.mkdir()
    source.write_text("stay", encoding="utf-8")
    step = _move(source, destination)
    watch = _approved(spa, [step])
    original_stat = Path.stat

    def stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        result = original_stat(path, follow_symlinks=follow_symlinks)
        if path == destination.parent:
            fields = list(result)
            fields[2] = result.st_dev + 1
            return os.stat_result(fields)
        return result

    monkeypatch.setattr(Path, "stat", stat)
    preview = _save(spa, _watch(spa), [step])["rehearsal"]
    assert not preview["approvable"] and "same filesystem volume" in preview["steps"][0]["reason"]
    result = spa.proactive.act(watch, _event(spa, watch, {}))
    assert not result["ok"] and "same filesystem volume" in result["why"]
    assert source.read_text(encoding="utf-8") == "stay" and not destination.exists()


def test_move_checks_for_reparse_points_on_the_live_destination_path(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    source, destination = folder / "a.pdf", folder / "filing" / "a.pdf"
    destination.parent.mkdir()
    source.write_text("stay", encoding="utf-8")
    watch = _approved(spa, [_move(source, destination)])
    original_lstat = Path.lstat

    def lstat(path: Path) -> Any:
        result = original_lstat(path)
        if path == destination.parent:
            return SimpleNamespace(
                st_mode=result.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
        return result

    monkeypatch.setattr(Path, "lstat", lstat)
    result = spa.proactive.act(watch, _event(spa, watch, {}))
    assert not result["ok"] and "redirected" in result["why"]
    assert source.is_file() and not destination.exists()


def test_an_effective_destination_that_appears_after_policy_is_never_replaced(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    source, filed = folder / "a.pdf", folder / "filed"
    filed.mkdir()
    collision = filed / source.name
    source.write_text("stay", encoding="utf-8")
    watch = _approved(spa, [_move(source, filed)])
    tools = spa.proactive._tools()
    original = next(t for t in tools if t.name == "move_file")

    def run(args: dict[str, Any]) -> str:
        # The policy has already accepted this step. The move itself must refuse the collision.
        collision.write_text("keep", encoding="utf-8")
        return original.run(args)

    monkeypatch.setattr(spa.proactive, "_tools", lambda: [
        replace(t, run=run) if t is original else t for t in tools
    ])  # fmt: skip
    result = spa.proactive.act(watch, _event(spa, watch, {}))
    assert not result["ok"] and not _stopped(spa)["evidence"]["changes"]
    assert source.read_text(encoding="utf-8") == "stay"
    assert collision.read_text(encoding="utf-8") == "keep"


def _deliver_suggestion(
    spa: Application, watch: dict[str, Any], evidence: dict[str, Any], fingerprint: str = "event"
) -> dict[str, Any]:
    row = _event(spa, watch, evidence, fingerprint)
    spa.watches._deliver([(row, False)])
    return next(i for i in _rpc(spa, "proactive.inbox")["items"] if i["id"] == row["id"])


@pytest.mark.parametrize("value", ["../outside", "..\\outside", "../outside/file.txt"])
def test_typed_evidence_traversal_never_enters_the_queue(spa: Application, value: str) -> None:
    path = _folder(spa) / "{rel}"
    watch = _save(spa, _watch(spa), [_write(path)])["watch"]
    assert "ask_later" not in _deliver_suggestion(spa, watch, {"rel": value})
    assert _rpc(spa, "proactive.ask_later_list") == {"items": []}
    assert list(_folder(spa).iterdir()) == []


@pytest.mark.parametrize("gate", ["payment", "delete", "code", "clipboard", "ui", "send", "upload"])
def test_forbidden_steps_are_never_queued_or_replayed(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
    gate: str,
) -> None:
    def forbidden(_args: dict[str, Any]) -> str:
        pytest.fail("a forbidden tool ran")

    flags: dict[str, Any] = {
        "payment": {"pays": lambda a: True}, "delete": {"side_effects": ("delete",)},
        "code": {"executes": lambda a: True}, "clipboard": {"side_effects": ("clipboard",)},
        "ui": {"side_effects": ("ui",)}, "send": {"sends": lambda a: True},
        "upload": {"uploads": lambda a: True},
    }  # fmt: skip
    unsafe = tool("unsafe", "Unsafe step", object_schema([]), risk="reversible", run=forbidden,
                  **flags[gate])  # fmt: skip
    monkeypatch.setattr(spa.proactive, "_tools", lambda: [unsafe])
    watch = _save(spa, _watch(spa), [{"tool": unsafe.name, "args": {}}])["watch"]
    item = _deliver_suggestion(spa, watch, {})
    assert "ask_later" not in item
    # Simulate a queued tool becoming unsafe after review. Replay must enforce the firewall too.
    now = datetime.now(UTC)
    key = spa.watch_store.queue_ask_later(
        watch, item["id"], {"tool_name": unsafe.name, "arguments": {}, "preview": "Unsafe step",
                            "risk": "reversible", "reason": "earlier configuration"},
        now.isoformat(), (now + timedelta(hours=1)).isoformat(),
    )  # fmt: skip
    with pytest.raises(RpcError, match="cannot be run"):
        _rpc(spa, "proactive.ask_later_run", ask_later_id=key, confirm=True)


def test_ask_later_requires_confirmation_replays_only_frozen_args_and_journals_undo(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    target = folder / "{filename}.txt"
    extra = folder / "extra.txt"
    watch = _save(spa, _watch(spa), [_write(target, "{filename}"), _write(extra)])["watch"]
    item = _deliver_suggestion(spa, watch, {"filename": "first.pdf"})
    queued = item["ask_later"]
    assert set(queued) == {
        "id", "item_id", "watch_id", "watch_revision", "tool", "arguments", "preview",
        "risk", "reason", "expires_at", "status",
    }  # fmt: skip
    assert queued["arguments"] == {"path": str(folder / "first.pdf.txt"), "content": "first.pdf"}
    assert queued["item_id"] == item["id"] and queued["watch_revision"] == watch["revision"]
    assert _rpc(spa, "automations.list")["ask_later"] == [queued]
    with pytest.raises(RpcError, match="Confirm"):
        _rpc(spa, "proactive.ask_later_run", ask_later_id=queued["id"], confirm=1)

    def refill(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("frozen arguments were filled again")

    monkeypatch.setattr(proactive, "fill_from_evidence", refill)
    result = _rpc(spa, "proactive.ask_later_run", ask_later_id=queued["id"], confirm=True)
    assert set(result) == {"ran", "chat_id", "undo_key", "ok", "why", "result"}
    assert result["ran"] is True and result["ok"]
    actual = folder / "first.pdf.txt"
    assert actual.read_text(encoding="utf-8") == "first.pdf" and not extra.exists()
    assert _rpc(spa, "proactive.ask_later_list") == {"items": []}
    receipt = _rpc(spa, "proactive.inbox")["items"][0]
    assert receipt["task_result"] and receipt["chat_id"] == result["chat_id"]
    assert receipt["undo_key"] == result["undo_key"] and "ask_later" not in receipt
    assert spa.watch_store.latest_evidence(watch["id"]) == item["evidence"]
    assert "first.pdf" not in str(receipt)
    with pytest.raises(RpcError, match="expired, was resolved"):
        _rpc(spa, "proactive.ask_later_run", ask_later_id=queued["id"], confirm=True)
    assert spa.task_undo.undo(result["undo_key"], result["chat_id"])["undone"] == 1
    assert _rpc(spa, "proactive.inbox")["items"][0]["undo_key"] is None
    assert not actual.exists()


def test_act_parks_an_eligible_live_ask_and_stops_the_remaining_steps(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = _folder(spa)
    first, skipped = folder / "first.txt", folder / "skipped.txt"
    calls: list[dict[str, Any]] = []

    def run(args: dict[str, Any]) -> str:
        calls.append(args)
        return "Reviewed."

    review = tool(
        "review_file", "Review an item by name.", object_schema(["name"], name=text_param("Name")),
        risk="read_only",
        risk_for=lambda args: "sensitive" if args["name"] == "review.pdf" else None,
        run=run,
    )  # fmt: skip
    tools = [*spa.proactive._tools(), review]
    monkeypatch.setattr(spa.proactive, "_tools", lambda: tools)
    watch = _approved(spa, [
        _write(first), {"tool": review.name, "args": {"name": "{filename}"}}, _write(skipped),
    ])  # fmt: skip
    item = _event(spa, watch, {"filename": "review.pdf"})
    outcome = spa.proactive.act(watch, item)
    assert outcome["decision"] == "ask" and outcome["failed_step"] == 1
    assert first.exists() and not skipped.exists() and calls == []
    assert _stopped(spa)["undo_key"] == outcome["undo_key"]
    [queued] = _rpc(spa, "proactive.ask_later_list")["items"]
    assert queued["item_id"] == item["id"] and queued["arguments"] == {"name": "review.pdf"}
    result = _rpc(spa, "proactive.ask_later_run", ask_later_id=queued["id"], confirm=True)
    assert result["ok"] and calls == [{"name": "review.pdf"}] and not skipped.exists()
    assert result["undo_key"] is None
    assert _rpc(spa, "proactive.inbox")["items"][0]["undo_key"] is None


@pytest.mark.parametrize("change", ["expired", "revision", "allowed_folders"])
def test_ask_later_refuses_stale_or_now_forbidden_approvals(
    spa: Application,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    now = datetime(2026, 12, 12, tzinfo=UTC)
    monkeypatch.setattr(spa.proactive, "_clock", lambda: now)
    monkeypatch.setattr(spa.watches, "_clock", lambda: now)
    path = _folder(spa) / "queued.txt"
    watch = _save(spa, _watch(spa), [_write(path)])["watch"]
    queued = _deliver_suggestion(spa, watch, {})["ask_later"]
    assert datetime.fromisoformat(queued["expires_at"]) == now + timedelta(hours=24)
    if change == "expired":
        now += timedelta(hours=24)
        assert _rpc(spa, "proactive.ask_later_list") == {"items": []}
    elif change == "revision":
        _save(spa, watch, [_write(path, "new content")])
    else:
        spa.settings = replace(spa.settings, allowed_folders=[], approval_mode="auto")
    with pytest.raises(RpcError, match=r"expired|outside your allowed folders"):
        _rpc(spa, "proactive.ask_later_run", ask_later_id=queued["id"], confirm=True)
    assert not path.exists()
    result = _rpc(spa, "proactive.ask_later_dismiss", ask_later_id=queued["id"])
    assert result == {"dismissed": True}
    assert any(row["kind"] == "ask_later_dismissed" for row in spa.audit.tail())


def test_skill_bridge_saves_only_enabled_skills_as_proposals(spa: Application) -> None:
    skill = "file-reports"
    spa.skill_save(new_skill_text(skill, "File reports.", "File a report."), None)
    spa.settings = replace(spa.settings, enabled_skills=[])
    folder = _folder(spa)
    filed = folder / "filed"
    filed.mkdir()
    params = {"target": {"path": str(folder)}, "steps": [_move("{path}", filed)]}
    with pytest.raises(RpcError, match="enabled skill"):
        _rpc(spa, "skills.save_as_routine", skill=skill, **params)
    spa.settings = replace(spa.settings, enabled_skills=[skill, "_drafts/example"])
    with pytest.raises(RpcError, match="enabled skill"):
        _rpc(spa, "skills.save_as_routine", skill="_drafts/example", **params)
    saved = _rpc(spa, "skills.save_as_routine", skill=skill, **params)
    assert saved["watch"]["status"] == "proposed" and saved["watch"]["level"] == "suggest"
    assert saved["rehearsal"]["approvable"] and not (folder / "sample.pdf").exists()
    assert any(row["kind"] == "skill_saved_as_routine" for row in spa.audit.tail())
    with pytest.raises(RpcError, match="Notice or Suggest"):
        _approval(spa, saved["rehearsal"])


@pytest.mark.parametrize("mode", ["act", "suggest"])
def test_replacement_at_the_observed_path_is_never_moved(spa: Application, mode: str) -> None:
    from spa_core.shared.paths import file_version

    source, destination = _folder(spa) / "source.txt", _folder(spa) / "destination.txt"
    source.write_text("first")
    steps = [_move("{path}", destination)]
    evidence = {"path": str(source), "source_version": file_version(source.stat())}
    if mode == "act":
        watch = _approved(spa, steps)
        item = _event(spa, watch, evidence)
    else:
        watch = _save(spa, _watch(spa), steps)["watch"]
        item = _deliver_suggestion(spa, watch, evidence)
    replacement = _folder(spa) / "other.txt"
    replacement.write_text("other")
    replacement.replace(source)
    if mode == "act":
        assert not spa.proactive.act(watch, item)["ok"]
    else:
        with pytest.raises(RpcError, match="changed"):
            _rpc(spa, "proactive.ask_later_run", ask_later_id=item["ask_later"]["id"], confirm=True)
    assert source.read_text() == "other"
    assert not destination.exists()


@pytest.mark.parametrize("reason", ["off", "dismiss"])
def test_orphan_approval_is_ineligible(spa: Application, reason: str) -> None:
    target = _folder(spa) / "new.txt"
    watch = _save(spa, _watch(spa), [_write(target)])["watch"]
    item = _deliver_suggestion(spa, watch, {})
    if reason == "off":
        spa.settings.proactivity_level = "off"
    else:
        _rpc(spa, "proactive.dismiss", item_id=item["id"])
    assert _rpc(spa, "proactive.ask_later_list") == {"items": []}
    with pytest.raises(RpcError):
        _rpc(spa, "proactive.ask_later_run", ask_later_id=item["ask_later"]["id"], confirm=True)
    assert not target.exists()
