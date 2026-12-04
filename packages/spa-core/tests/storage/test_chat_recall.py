"""The recall index in chats.db (ADR-0034): what is indexed, search, deletion, migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from spa_core.agent.recall import search_terms
from spa_core.storage.chats import ChatStore


def _chat(store: ChatStore) -> str:
    chat = store.create("trip")
    store.add_event(
        chat, "instruction.received", {"task_id": "t1", "text": "Book the Lisbon hotel"}
    )
    store.add_event(chat, "tool.started", {"task_id": "t1", "tool": "web_fetch", "arguments": {}})
    store.add_event(
        chat, "tool.finished", {"task_id": "t1", "tool": "web_fetch", "preview": "Hotel Avenida"}
    )
    store.add_event(chat, "agent.message", {"task_id": "t1", "text": "Checking prices."})
    store.add_event(chat, "task.completed", {"task_id": "t1", "answer": "Booked room 214."})
    return chat


def _find(store: ChatStore, chat: str, words: str, **kw) -> list[dict]:
    return store.search(chat, search_terms(words) or "", **kw)


def test_messages_and_tool_results_are_indexed_with_their_speaker(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    assert store.recall_ready
    chat = _chat(store)
    assert [r["speaker"] for r in _find(store, chat, "lisbon")] == ["user"]
    assert [r["speaker"] for r in _find(store, chat, "avenida")] == ["tool:web_fetch"]
    assert [r["speaker"] for r in _find(store, chat, "214")] == ["assistant"]
    assert _find(store, chat, "prices")[0]["text"] == "Checking prices."
    assert _find(store, chat, "web_fetch") == []  # tool starts are not indexed
    hit = _find(store, chat, "lisbon")[0]
    assert hit["time"] > 0 and hit["seq"] > 0


def test_search_reads_one_chat_and_only_before_a_point(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    a, b = _chat(store), _chat(store)
    hits = _find(store, a, "lisbon")
    assert len(hits) == 1 and _find(store, b, "lisbon")[0]["seq"] != hits[0]["seq"]
    assert _find(store, a, "lisbon", before=hits[0]["seq"]) == []
    assert len(_find(store, a, "lisbon", before=hits[0]["seq"] + 1)) == 1


def test_recall_never_indexes_its_own_results(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("x")
    store.add_event(
        chat, "tool.finished", {"task_id": "t", "tool": "recall_chat", "preview": "zebra"}
    )
    store.add_event(chat, "agent.recalled", {"task_id": "t", "excerpts": [{"text": "zebra"}]})
    assert _find(store, chat, "zebra") == []


def test_long_messages_come_back_as_a_snippet(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("x")
    text = " ".join(["filler"] * 200) + " the key is orchid " + " ".join(["filler"] * 200)
    store.add_event(chat, "instruction.received", {"task_id": "t", "text": text})
    hit = _find(store, chat, "orchid")[0]
    assert "orchid" in hit["snippet"] and len(hit["snippet"]) < 600


def test_deleting_a_chat_or_all_chats_deletes_its_index(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    a, b = _chat(store), _chat(store)
    store.delete(a)
    count = lambda: store._db.execute("SELECT COUNT(*) FROM recall").fetchone()[0]  # noqa: E731
    assert _find(store, a, "lisbon") == [] and count() == 4
    store.delete_all()
    assert _find(store, b, "lisbon") == [] and count() == 0


def test_the_index_is_built_for_chats_stored_before_it_existed(tmp_path: Path) -> None:
    path = tmp_path / "chats.db"
    store = ChatStore(path)
    chat = _chat(store)
    store._db.execute("DROP TABLE recall")  # a chats.db from before ADR-0034
    store._db.commit()
    store._db.close()
    reopened = ChatStore(path)
    assert [r["speaker"] for r in _find(reopened, chat, "avenida")] == ["tool:web_fetch"]
    # A newer index version rebuilds it once.
    reopened._db.execute("UPDATE meta SET value = '0' WHERE key = 'recall_version'")
    reopened._db.execute("DELETE FROM recall")
    reopened._db.commit()
    reopened._db.close()
    assert len(_find(ChatStore(path), chat, "lisbon")) == 1


def test_hostile_queries_find_nothing_and_never_raise(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = _chat(store)
    for bad in ['"', "NEAR(a b)", "text:lisbon", "-x*", "AND OR NOT", "lisbon) OR (", "^*"]:
        store.search(chat, bad)  # raw FTS5 syntax: no error, at most no hits
        terms = search_terms(bad)
        assert terms is None or all(t.startswith('"') for t in terms.split(" OR "))
    assert len(_find(store, chat, 'lisbon") OR ("x')) == 1


def test_without_fts5_recall_is_off_and_chats_still_work(tmp_path: Path, monkeypatch) -> None:
    real = sqlite3.connect

    class NoFts:
        def __init__(self, *a, **kw) -> None:
            self._db = real(*a, **kw)

        def execute(self, sql, *args):
            if "fts5" in sql:
                raise sqlite3.OperationalError("no such module: fts5")
            return self._db.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._db, name)

    monkeypatch.setattr(sqlite3, "connect", NoFts)
    store = ChatStore(tmp_path / "chats.db")
    assert not store.recall_ready
    chat = _chat(store)
    assert store.search(chat, '"lisbon"') == [] and len(store.events(chat)) == 5
    assert store.delete(chat)
