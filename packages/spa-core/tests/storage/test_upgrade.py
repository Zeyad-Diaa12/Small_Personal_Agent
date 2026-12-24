"""Logs and chats kept before keys were masked are cleaned once on upgrade (ADR-0073)."""

from __future__ import annotations

import json
import random
import sqlite3
import string
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.storage import audit, chats
from spa_core.storage.audit import AuditLog
from spa_core.storage.chats import ChatStore
from spa_core.storage.redact import MARK

_LETTERS = string.ascii_letters + string.digits
KEY = "sk-" + "".join(random.Random(23).choices(_LETTERS, k=40))  # noqa: S311 - made up
NOW = "2026-12-01T10:00:00+00:00"


def _old_log(path: Path, *entries: dict[str, Any], junk: str = "") -> None:
    lines = "".join(json.dumps({"time": NOW, **entry}) + "\n" for entry in entries)
    path.write_text(lines + junk, encoding="utf-8")


def _entries(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _no_key_in(folder: Path) -> None:
    for path in folder.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path.name


def _raw_item(store: ChatStore, chat: str, kind: str, payload: Any) -> int:
    """A row as an earlier version saved it: nothing masked."""
    with store._tx():
        cursor = store._db.execute(
            "INSERT INTO items (chat_id, kind, payload) VALUES (?, ?, ?)",
            (chat, kind, json.dumps(payload)),
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid


def _raw_event(store: ChatStore, chat: str, method: str, params: dict[str, Any]) -> int:
    seq = _raw_item(store, chat, "event", {"method": method, "params": params, "time": 1})
    with store._tx():
        store._index(seq, chat, method, params, 1)
    return seq


def _old_chat(store: ChatStore) -> str:
    chat = store.create("a chat")
    with store._tx():
        store._db.execute("UPDATE chats SET title = ? WHERE id = ?", (f"use {KEY}", chat))
    _raw_event(store, chat, "instruction.received", {"text": f"welcome, use {KEY} here"})
    _raw_event(
        store,
        chat,
        "tool.finished",
        {"tool": "read_file", "preview": f"api_key={KEY}", "arguments": {"password": "hunter2x9"}},
    )
    raw = json.dumps({"path": "a.txt", "content": f"api_key={KEY}"})
    call = {"name": "write_file", "arguments": json.loads(raw), "raw": raw, "id": "1"}
    _raw_item(
        store,
        chat,
        "history",
        [
            {"role": "user", "content": f"api_key={KEY}", "tool_calls": [], "tool_call_id": None},
            {"role": "assistant", "content": "", "tool_calls": [call], "tool_call_id": None},
            {"role": "tool", "content": f"password: {KEY}", "tool_calls": [], "tool_call_id": "1"},
        ],
    )
    _raw_item(store, chat, "change", {"kind": "created", "path": "a.txt", "task": "t1"})
    return chat


def _rows(store: ChatStore, kind: str) -> list[tuple[int, str]]:
    return store._db.execute(
        "SELECT seq, payload FROM items WHERE kind = ? ORDER BY seq", (kind,)
    ).fetchall()


class StopAfter(threading.Event):
    """Set after it has been asked ``n`` times: SPA closing in the middle of the clean-up."""

    def __init__(self, n: int) -> None:
        super().__init__()
        self.left = n

    def is_set(self) -> bool:
        self.left -= 1
        return self.left < 0


# ---- the log --------------------------------------------------------------------------------


def test_old_log_entries_are_rewritten_as_they_are_kept_now(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    _old_log(
        path,
        {"kind": "tool_result", "task_id": "t1", "tool": "read_file", "ok": True,
         "result": f"api_key={KEY}\n" + "x" * 500},
        {"kind": "tool_check", "tool": "write_file", "decision": "allow",
         "arguments": {"path": "a.txt", "content": f"line\n{KEY}"}},
        {"kind": "task_completed", "answer": f"Done.\nThe key is {KEY}"},
        {"kind": "tool_invalid", "tool": "write_file",
         "error": f"Error: invalid arguments at $.content: '{KEY}' is too long"},
        {"kind": "instruction", "text": f"use {KEY} for it"},
        junk=f"not an entry {KEY}\n[1, 2]\n",
    )  # fmt: skip
    log = AuditLog(path)
    assert log.upgrade(threading.Event()) is True
    _no_key_in(tmp_path)
    result, check, done, invalid, said = _entries(path)
    assert "result" not in result
    assert result["result_chars"] == len(f"api_key={KEY}\n") + 500
    assert len(result["result_hash"]) == 12 and result["ok"] is True
    assert check["arguments"]["path"] == "a.txt"
    assert set(check["arguments"]["content"]) == {"chars", "hash"}
    assert set(done["answer"]) == {"chars", "hash"}
    assert invalid["error"] == "invalid arguments"
    assert said["text"] == f"use {MARK} for it"
    assert {e["time"] for e in _entries(path)} == {NOW}


def test_a_log_larger_than_the_limit_keeps_its_newest_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit, "MAX_BYTES", 2000)
    _old_log(tmp_path / "audit.1.jsonl", *[{"kind": "old", "n": n} for n in range(500)])
    log = AuditLog(tmp_path / "audit.jsonl")
    assert log.upgrade(threading.Event()) is True
    kept = [e["n"] for e in _entries(tmp_path / "audit.1.jsonl")]
    assert kept == list(range(kept[0], 500))
    assert 4000 < (tmp_path / "audit.1.jsonl").stat().st_size <= 6000


def _during(monkeypatch: pytest.MonkeyPatch, do: Any) -> None:
    """Run ``do`` once, in the middle of the rewrite."""
    original, done = audit._upgraded, []

    def change(raw: bytes, mask: Any) -> bytes:
        if not done:
            done.append(True)
            do()
        return original(raw, mask)

    monkeypatch.setattr(audit, "_upgraded", change)


def test_entries_written_during_the_clean_up_are_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    _old_log(path, *[{"kind": "old", "n": n} for n in range(20)])
    log = AuditLog(path)
    _during(monkeypatch, lambda: log.write("new", n=100))
    assert log.upgrade(threading.Event()) is True
    assert [e["n"] for e in _entries(path)] == [*range(20), 100]


def test_a_rotation_during_the_clean_up_leaves_no_old_entry_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit, "MAX_BYTES", 4000)
    path = tmp_path / "audit.jsonl"
    _old_log(path, *[{"kind": "old", "n": n, "result": KEY} for n in range(30)])
    log = AuditLog(path)

    def fill() -> None:
        for n in range(100, 140):
            log.write("new", n=n)

    _during(monkeypatch, fill)
    assert log.upgrade(threading.Event()) is True
    _no_key_in(tmp_path)
    kept = [e["n"] for e in log.tail(500)]
    assert kept == [*range(30), *range(100, 140)]


def test_clearing_during_the_clean_up_brings_nothing_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    _old_log(path, *[{"kind": "old", "n": n} for n in range(20)])
    log = AuditLog(path)
    _during(monkeypatch, log.clear)
    assert log.upgrade(threading.Event()) is True
    assert [e["kind"] for e in _entries(path)] == ["log_cleared"]
    assert [p.name for p in tmp_path.iterdir()] == ["audit.jsonl"]


def test_stopping_leaves_the_log_for_the_next_start(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    _old_log(path, *[{"kind": "old", "n": n, "result": KEY} for n in range(20)])
    before = path.read_bytes()
    log = AuditLog(path)
    assert log.upgrade(StopAfter(5)) is False
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["audit.jsonl"]
    assert log.upgrade(threading.Event()) is True
    _no_key_in(tmp_path)


# ---- chats ----------------------------------------------------------------------------------


def test_old_chats_are_masked_and_undo_records_stay_as_they_were(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = _old_chat(store)
    changes, events = _rows(store, "change"), len(_rows(store, "event"))
    updated = store.get(chat)["updated"]  # type: ignore[index]
    assert not store.cleaned()
    assert store.clean(threading.Event()) is True
    assert store.cleaned()
    _no_key_in(tmp_path)
    assert _rows(store, "change") == changes
    assert len(_rows(store, "event")) == events
    found = store.get(chat)
    assert found is not None and found["updated"] == updated and MARK in found["title"]
    assert b"hunter2x9" not in _rows(store, "event")[1][1].encode()
    history = store.history(chat)
    assert [m.role for m in history] == ["user", "assistant", "tool"]
    raw = history[1].tool_calls[0].raw_arguments
    assert raw is not None and MARK in raw and MARK in history[0].content
    assert json.loads(raw)["path"] == "a.txt"
    assert [r["speaker"] for r in store.search(chat, "welcome")] == ["user"]
    assert not store.search(chat, KEY.split("-")[1])
    store.close()
    _no_key_in(tmp_path)


def test_it_runs_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ChatStore(tmp_path / "chats.db")
    _old_chat(store)
    assert store.clean(threading.Event()) is True
    monkeypatch.setattr(chats, "_masked", lambda kind, payload: pytest.fail("ran again"))
    assert store.clean(threading.Event()) is True


@pytest.mark.parametrize(
    ("checks", "indexed"),
    [(4, True), (16, False)],  # among the 15 rows; after the old index is dropped
)
def test_a_start_that_is_interrupted_finishes_the_next_time(
    tmp_path: Path, checks: int, indexed: bool
) -> None:
    store = ChatStore(tmp_path / "chats.db")
    kept = [_old_chat(store) for _ in range(5)]
    assert store.clean(StopAfter(checks)) is False
    assert not store.cleaned()
    assert bool(store.search(kept[-1], "welcome")) is indexed
    store.close()
    store = ChatStore(tmp_path / "chats.db")
    assert store.clean(threading.Event()) is True
    _no_key_in(tmp_path)
    for chat in kept:
        assert len(store.history(chat)) == 3
        assert store.search(chat, "welcome")


def test_a_failure_loses_no_chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ChatStore(tmp_path / "chats.db")
    kept = [_old_chat(store) for _ in range(3)]
    original, calls = chats._masked, []

    def fails(kind: str, payload: str) -> str:
        calls.append(kind)
        if len(calls) == 4:
            raise sqlite3.OperationalError("disk is full")
        return original(kind, payload)

    monkeypatch.setattr(chats, "_masked", fails)
    with pytest.raises(sqlite3.OperationalError):
        store.clean(threading.Event())
    assert not store.cleaned()
    for chat in kept:
        assert len(store.history(chat)) == 3 and len(store.events(chat)) == 2
    monkeypatch.setattr(chats, "_masked", original)
    assert store.clean(threading.Event()) is True
    _no_key_in(tmp_path)


def test_a_large_store_is_cleaned_without_holding_up_chats(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("a large chat")
    text = ("the quick brown fox visits example.org on 2026-12-01. " * 200)[:10_000]
    event = json.dumps({"method": "agent.message", "params": {"text": text}, "time": 1})
    with store._tx():
        store._db.executemany(
            "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'event', ?)",
            [(chat, event)] * 2000,  # 20 MB
        )
    done: list[bool] = []
    worker = threading.Thread(target=lambda: done.append(store.clean(threading.Event())))
    worker.start()
    slowest, written = 0.0, 0
    while worker.is_alive():
        started = time.monotonic()
        store.add_event(chat, "agent.message", {"text": "hello"})
        slowest, written = max(slowest, time.monotonic() - started), written + 1
        time.sleep(0.01)
    worker.join()
    assert done == [True] and written > 3
    assert slowest < 2.0  # the last step, rewriting the file, is the longest wait
    assert len(_rows(store, "event")) == 2000 + written
