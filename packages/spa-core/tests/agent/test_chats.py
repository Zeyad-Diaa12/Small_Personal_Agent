"""The open chat: recording agent events, switching chats, and refusing while busy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.chats import ChatBusy, ChatSession
from spa_core.storage.chats import ChatStore
from spa_model import Message, ModelResponse


class Fixture:
    def __init__(self, tmp_path: Path) -> None:
        self.store = ChatStore(tmp_path / "chats.db")
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.loaded: list[list[Message]] = []
        self.busy = False
        self.session = self.make()

    def make(self) -> ChatSession:
        return ChatSession(
            self.store,
            emit=lambda m, p: self.events.append((m, p)),
            load_history=lambda history, tainted, private, read_text: self.loaded.append(history),
            busy=lambda: self.busy,
        )

    def task(self, text: str, answer: str) -> None:
        self.session.record("instruction.received", {"task_id": "t1", "text": text})
        self.session.record("task.completed", {"task_id": "t1", "answer": answer})
        self.session.save_history([Message("user", text), Message("assistant", answer)])


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path)


def test_a_chat_starts_with_its_first_message(fx: Fixture) -> None:
    fx.session.record("tool.finished", {"task_id": "t1"})  # nothing open yet: ignored
    fx.session.record("model.status", {"state": "ready"})  # not a chat event
    assert fx.store.list() == []
    fx.task("What time is it?", "Noon.")
    chats = fx.store.list()
    assert len(chats) == 1 and chats[0]["title"] == "What time is it?"
    assert fx.events[-1] == (
        "chats.changed",
        {"active": chats[0]["id"], "title": "What time is it?", "reload": False},
    )
    current = fx.session.current()
    assert [e["method"] for e in current["events"]] == ["instruction.received", "task.completed"]


def test_switching_chats_brings_back_the_model_history(fx: Fixture) -> None:
    fx.task("first question", "first answer")
    first = fx.session.active
    fx.session.new()
    assert fx.session.active is None and fx.loaded[-1] == []
    fx.task("second question", "second answer")
    assert fx.session.active != first and len(fx.store.list()) == 2
    opened = fx.session.open(first)  # type: ignore[arg-type]
    assert opened["title"] == "first question"
    assert [m.content for m in fx.loaded[-1]] == ["first question", "first answer"]
    assert fx.events[-1][1]["reload"] is True
    # a restart reopens the same chat
    again = fx.make()
    again.restore()
    assert again.active == first and fx.loaded[-1][0].content == "first question"


def test_nothing_switches_while_a_task_runs(fx: Fixture) -> None:
    fx.task("question", "answer")
    other = fx.store.create("other")
    fx.busy = True
    for action in (fx.session.new, lambda: fx.session.open(other), fx.session.delete_all,
                   lambda: fx.session.delete(fx.session.active or "")):  # fmt: skip
        with pytest.raises(ChatBusy):
            action()
    fx.session.delete(other)  # another chat may go
    fx.session.rename(fx.session.active or "", "Renamed")  # and renaming is harmless
    assert [c["title"] for c in fx.store.list()] == ["Renamed"]


def test_deleting_the_open_chat_starts_afresh(fx: Fixture) -> None:
    fx.task("question", "answer")
    fx.session.delete(fx.session.active or "")
    assert fx.session.active is None and fx.loaded[-1] == [] and fx.store.count() == 0
    with pytest.raises(ValueError, match="no longer exists"):
        fx.session.open("missing")


def test_the_agent_saves_its_history_after_each_task(harness) -> None:
    saved: list[list[Message]] = []
    h = harness([ModelResponse(text="Hello!")])
    h.agent._on_history = saved.append
    h.agent.submit("hi")
    h.wait_for("task.completed")
    h.wait_for("session.idle")
    assert [m.content for m in saved[-1]] == ["hi", "Hello!"]
    h.agent.load_history([])
    with pytest.raises(RuntimeError):
        h.agent._task = {"id": "t9"}
        h.agent.load_history([])
