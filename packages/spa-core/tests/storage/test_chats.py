"""Past chats on disk: events, the model's history, titles, deletion and the open chat."""

from __future__ import annotations

from pathlib import Path

from spa_core.storage.chats import MAX_STRING, ChatStore, title_from
from spa_model import Message, ToolCall


def test_events_and_history_round_trip(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("Open   the rec_sys\nPowerPoint")
    assert store.get(chat)["title"] == "Open the rec_sys PowerPoint"  # type: ignore[index]
    store.add_event(chat, "instruction.received", {"task_id": "t1", "text": "hi"})
    store.add_event(chat, "tool.started", {"task_id": "t1", "arguments": {"c": "x" * 9_000}})
    events = store.events(chat)
    assert [e["method"] for e in events] == ["instruction.received", "tool.started"]
    assert len(events[1]["params"]["arguments"]["c"]) == MAX_STRING + 1
    assert all(isinstance(e["time"], int) for e in events)

    history = [
        Message("user", "hi"),
        Message("assistant", "", (ToolCall("clock", {}, None, "call_1"),)),
        Message("tool", "12:00", tool_call_id="call_1"),
        Message("assistant", "It is noon."),
    ]
    store.save_history(chat, history[:2])
    store.save_history(chat, history)  # replaced, not appended
    assert store.history(chat) == history


def test_list_rename_delete_and_active(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    a, b = store.create("first"), store.create("second")
    store.add_event(a, "instruction.received", {"text": "again"})  # a is now the newest
    listed = store.list()
    assert [c["id"] for c in listed] == [a, b] and listed[0]["messages"] == 1
    assert store.rename(b, "  renamed  ") and store.get(b)["title"] == "renamed"  # type: ignore[index]
    store.set_active(a)
    assert ChatStore(tmp_path / "chats.db").active() == a  # survives a restart
    assert store.delete(a) and store.events(a) == [] and store.count() == 1
    assert store.delete_all() == 1 and store.list() == []


def test_titles_are_one_short_line() -> None:
    assert title_from("a\n b\tc") == "a b c"
    assert len(title_from("x" * 500)) == 80


def test_the_private_mark_survives_a_restart(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("hello")
    assert store.private(chat) is None  # saved before SPA recorded it: unknown
    store.save_history(chat, [Message("user", "hi")], tainted=False, private=True)
    assert store.private(chat) is True
    assert ChatStore(tmp_path / "chats.db").private(chat) is True
    store.save_history(chat, [Message("user", "hi")])
    assert store.private(chat) is False


def test_the_read_mark_survives_a_restart(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("hello")
    store.save_history(chat, [Message("user", "hi")])
    assert store.read_text(chat) is None  # saved without it: unknown
    store.save_history(chat, [Message("user", "hi")], read_text=False)
    assert store.read_text(chat) is False
    store.save_history(chat, [Message("user", "hi")], read_text=True)
    assert ChatStore(tmp_path / "chats.db").read_text(chat) is True


def test_a_watch_notice_counts_as_having_read_files(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat = store.create_proactive("Watch", "Folder", "A file changed", tainted=True)
    assert store.read_text(chat) is True


def test_the_chat_remembers_whether_it_read_outside_text(tmp_path: Path) -> None:
    from spa_core.agent.chats import ChatSession

    store = ChatStore(tmp_path / "chats.db")
    chat = store.create("hello")
    assert store.tainted(chat) is None  # saved before SPA recorded it: unknown
    store.save_history(chat, [Message("user", "hi")], tainted=True)
    assert store.tainted(chat) is True
    store.save_history(chat, [Message("user", "hi")])
    assert store.tainted(chat) is False

    store.save_history(chat, [Message("user", "hi")], tainted=True)
    loaded: list[tuple[int, bool | None]] = []
    session = ChatSession(
        store, emit=lambda m, p: None, load_history=lambda h, t, p, r: loaded.append((len(h), t)),
        busy=lambda: False,
    )  # fmt: skip
    session.open(chat)
    session.new()
    assert loaded == [(1, True), (0, False)]
