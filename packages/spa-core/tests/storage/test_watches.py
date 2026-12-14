"""Watch transactions, inbox states, and routine counts against local SQLite."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from spa_core.storage.watches import NewItem, WatchStore, canonical_hash

ITEM: NewItem = {
    "fingerprint": "first-version",
    "title": "Folder changed",
    "summary": "A file was added.",
    "source_label": "Project folder",
    "evidence": {"added": ["example.txt"]},
}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[WatchStore]:
    watches = WatchStore(tmp_path / "watches.db")
    try:
        yield watches
    finally:
        watches.close()


@pytest.mark.parametrize("claimed", [True, False])
def test_pause_cancels_a_queued_analysis_without_replaying_it(
    store: WatchStore, claimed: bool
) -> None:
    draft = store.create_watch(
        name="Report",
        kind="time",
        level="notice",
        target={"every_s": 3600},
        predicate={},
        interval_s=3600,
        review=("chat", "turn", None, None),
        analysis={"objective": "Summarize"},
    )
    watch = store.activate_analysis(draft["id"], canonical_hash(draft), "scope")
    notice = store.commit_check(
        watch["id"],
        watch["revision"],
        state={},
        item={
            **ITEM,
            "summary": "Scheduled task pending.",
            "evidence": {"scheduled_analysis": True, "analysis_pending": True},
        },
    )
    assert notice
    key = notice["id"]
    if claimed:
        assert store.claim_analysis(key, datetime.now(UTC))
    store.update_watch(watch["id"], status="paused")
    if claimed:
        assert not store.finish_analysis(key, "Stale result")
    assert not store.claim_analysis(key, datetime.now(UTC))
    item = store.get_item(key)
    assert item and not item["evidence"].get("analysis_pending")
    assert "cancelled" in item["summary"]


def _watch(store: WatchStore) -> dict[str, Any]:
    return store.create_watch(
        name="Project folder", kind="folder", target={"path": "project"},
        predicate={"kind": "changed"}, interval_s=30, level="notice", status="active",
    )  # fmt: skip


def test_watch_crud_and_revision_invalidation(store: WatchStore) -> None:
    watch = _watch(store)
    watch_id = watch["id"]
    assert store.list_watches("active") == [watch]
    state = store.get_state(watch_id)
    assert state is not None and state["cursor"] is None
    assert store.update_state(watch_id, cursor={"name": "file.txt"})

    updated = store.update_watch(watch_id, target={"path": "elsewhere"})
    assert updated is not None and updated["revision"] > watch["revision"]
    assert store.update_watch(watch_id, expected_revision=watch["revision"], level="off") is None
    stale = store.commit_check(watch_id, watch["revision"], state={"cursor": "stale"}, item=ITEM)
    assert stale is None
    state = store.get_state(watch_id)
    assert state is not None and state["cursor"] is None
    assert store.commit_check(watch_id, updated["revision"], state={}, item=ITEM) is not None
    assert store.delete_watch(watch_id)
    assert store.get_watch(watch_id) is None and store.get_state(watch_id) is None
    assert store.list_inbox() == []


def test_atomic_cursor_and_item_commit_with_revision_dedup(store: WatchStore) -> None:
    watch = _watch(store)
    watch_id, revision = watch["id"], watch["revision"]
    assert store.commit_check(watch_id, revision, state={"cursor": 1}, item=ITEM) is not None
    assert store.commit_check(watch_id, revision, state={"cursor": 2}, item=ITEM) is None
    state = store.get_state(watch_id)
    assert state is not None and state["cursor"] == 2
    assert state["last_fingerprint"] == ITEM["fingerprint"]
    invalid: NewItem = {**ITEM, "fingerprint": "invalid", "evidence": {"value": float("nan")}}
    with pytest.raises(ValueError):
        store.commit_check(watch_id, revision, state={"cursor": 3}, item=invalid)
    state = store.get_state(watch_id)
    assert state is not None and state["cursor"] == 2

    updated = store.update_watch(watch_id, predicate={"kind": "appeared"})
    assert updated is not None
    assert store.commit_check(watch_id, updated["revision"], state={"cursor": 4}, item=ITEM)
    assert len(store.list_inbox()) == 2


def test_inbox_snooze_dismiss_and_open(store: WatchStore) -> None:
    watch = _watch(store)
    watch_id, revision = watch["id"], watch["revision"]
    first = store.commit_check(watch_id, revision, state={}, item=ITEM)
    assert first is not None
    assert store.mark_read(first["id"])
    until = "2026-12-12T15:00:00+02:00"
    assert store.snooze(first["id"], until)
    assert store.list_inbox(now="2026-12-12T12:59:59Z") == []
    assert store.list_inbox(now="2026-12-12T13:00:00Z")[0]["status"] == "unread"
    assert store.dismiss(first["id"]) and not store.dismiss(first["id"])
    state = store.get_state(watch_id)
    assert state is not None and state["consecutive_dismissals"] == 1

    second = store.commit_check(
        watch_id, revision, state={}, item={**ITEM, "fingerprint": "second-version"}
    )
    assert second is not None
    assert store.mark_opened(second["id"], "chat-id")
    assert not store.mark_opened(second["id"], "other-chat")
    assert store.list_inbox(status="opened")[0]["chat_id"] == "chat-id"
    state = store.get_state(watch_id)
    assert state is not None and state["consecutive_dismissals"] == 0


def test_concurrent_routine_counters_propose_once_across_connections(
    store: WatchStore, tmp_path: Path
) -> None:
    path = tmp_path / "watches.db"
    with sqlite3.connect(path) as probe:
        assert probe.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    probe.close()
    assert not store.record_routine_use("list_files", "project", "2026-12-09")
    assert not store.record_routine_use("list_files", "project", "2026-12-09")
    other = WatchStore(path)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(store.record_routine_use, "list_files", "project", "2026-12-10")
            second = workers.submit(other.record_routine_use, "list_files", "project", "2026-12-10")
            assert [first.result(), second.result()].count(True) == 1
            assert not other.record_routine_use("list_files", "other", "2026-12-10")
    finally:
        other.close()
