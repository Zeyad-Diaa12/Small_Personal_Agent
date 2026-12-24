"""What a chat has read is marked and kept with it (ADR-0027, ADR-0041, ADR-0057, ADR-0073).
Commands run only inside temporary folders."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.chats import ChatSession
from spa_core.agent.state import SessionState
from spa_core.storage.chats import ChatStore
from spa_core.storage.skills import SkillStore, new_skill_text
from spa_core.tools.builtin import shell
from spa_core.tools.builtin.skills import skill_tools
from spa_model import Message, ModelResponse


def _ok(tmp_path: Path) -> Path:
    folder = tmp_path / "ok"
    folder.mkdir(exist_ok=True)
    return folder


def _run(h: Any, instruction: str, *, asks: bool = True) -> None:
    """Submit, allow the card if one is expected, and wait for the task to end."""
    h.agent.submit(instruction)
    if asks:
        h.agent.respond(h.wait_for("approval.requested")["approval_id"], "approve")
    h.wait_for("task.completed")


def _answers(h: Any) -> list[str]:
    """What each tool answered, as the chat shows it: proof that it really ran."""
    return [p["preview"] for m, p in h.events if m in ("tool.finished", "tool.failed")]


@pytest.mark.parametrize(
    ("command", "outcome"),
    [
        ("echo done", "The command finished"),
        ("exit 3", "exit code 3"),
        ("sleep 30", "stopped after 3 seconds"),
    ],
)
def test_command_output_marks_the_chat(
    harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, outcome: str
) -> None:
    """Also when it failed or ran out of time: its output still reaches the model."""
    monkeypatch.setattr(shell, "TIMEOUT_S", 3 if command == "sleep 30" else 30)
    ok = _ok(tmp_path)
    call = {"command": command, "folder": str(ok)}
    h = harness(
        [ModelResponse.of_call("run_command", call), ModelResponse.of_text("Ran.")],
        extra=shell.shell_tools(lambda: [str(ok)]),
    )
    assert not h.agent.tainted and not h.agent.private
    _run(h, "run it")
    assert h.agent.tainted and h.agent.private
    [answer] = _answers(h)
    assert outcome in answer


def test_skill_script_output_marks_the_chat(harness, tmp_path: Path) -> None:
    store = SkillStore(tmp_path / "skills")
    store.save(new_skill_text("notes", "Write notes.", "Run the script."))
    script = store.folder_of("notes") / "scripts" / "hello.py"
    script.parent.mkdir()
    script.write_text("print('hello')", encoding="utf-8")
    call = {"name": "notes", "script": "scripts/hello.py"}
    h = harness(
        [ModelResponse.of_call("run_skill_script", call), ModelResponse.of_text("Ran.")],
        extra=skill_tools(store, lambda: ["notes"]),
    )
    _run(h, "run the skill script")
    assert h.agent.tainted and h.agent.private
    [answer] = _answers(h)
    assert "hello" in answer


def test_moving_a_file_counts_as_reading_it(harness, tmp_path: Path, tools) -> None:
    ok, outside = _ok(tmp_path), tmp_path / "elsewhere"
    outside.mkdir()
    source = outside / "report.txt"
    source.write_text("figures", encoding="utf-8")
    move = {"source": str(source), "destination": str(ok / "report.txt")}
    assert tools["move_file"].reads(move) == [str(source)]
    h = harness([ModelResponse.of_call("move_file", move), ModelResponse.of_text("Moved.")])
    _run(h, f"move {source} into ok")
    assert (ok / "report.txt").exists()
    assert h.agent.tainted and h.agent.private


@pytest.mark.parametrize(
    ("destination", "action"),
    [
        ("archive/Report.txt", "allow"),  # the user named the folder and the file
        ("hidden/Report.txt", "ask"),  # the user did not name this folder
    ],
)
def test_a_move_the_user_did_not_name_still_asks_after_outside_text(
    tools, check, tmp_path: Path, destination: str, action: str
) -> None:
    (tmp_path / "archive").mkdir()
    (tmp_path / "hidden").mkdir()
    (tmp_path / "Report.txt").write_text("figures", encoding="utf-8")
    move = {"source": str(tmp_path / "Report.txt"), "destination": str(tmp_path / destination)}
    decision = check(
        tools["move_file"], move, allowed=[tmp_path], mode="auto", tainted=True,
        user_words="move Report.txt into the archive folder",
    )  # fmt: skip
    assert decision.action == action


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere these are two files")
def test_a_case_only_rename_is_not_an_unrequested_copy(tools, check, tmp_path: Path) -> None:
    (tmp_path / "Report.txt").write_text("figures", encoding="utf-8")
    move = {"source": str(tmp_path / "Report.txt"), "destination": str(tmp_path / "report.txt")}
    decision = check(tools["move_file"], move, allowed=[tmp_path], mode="auto", tainted=True)
    assert "did not name" not in decision.reason


@pytest.mark.parametrize(("messages", "read_text"), [([], False), ([Message("user", "hi")], True)])
def test_a_chat_without_the_read_mark_counts_as_having_read_if_it_has_messages(
    messages: list[Message], read_text: bool
) -> None:
    session = SessionState(read_text=not read_text)
    session.load_history(messages, tainted=False, private=False)
    assert session.read_text is read_text
    session.load_history(messages, tainted=False, private=False, read_text=False)
    assert session.read_text is False


def _chats(h: Any, database: Path) -> ChatSession:
    """The app's wiring: what the chat shows and what it has read go to the chat store."""
    session = ChatSession(
        ChatStore(database),
        emit=lambda m, p: None,
        load_history=h.agent.load_history,
        busy=lambda: h.agent.busy,
        tainted=lambda: h.agent.tainted,
        private=lambda: h.agent.private,
        read_text=lambda: h.agent.read_text,
    )
    emit = h.agent._emit
    h.agent._emit = lambda m, p: (emit(m, p), session.record(m, p))
    h.agent._on_history = session.save_history
    return session


def _marks(h: Any) -> tuple[bool, bool, bool]:
    return h.agent.tainted, h.agent.private, h.agent.read_text


@pytest.mark.parametrize(
    ("command", "marks"), [(False, (False, True, True)), (True, (True, True, True))]
)
def test_all_three_marks_come_back_with_the_chat(
    harness, tmp_path: Path, command: bool, marks: tuple[bool, bool, bool]
) -> None:
    ok = _ok(tmp_path)
    (ok / "note.txt").write_text("remember the milk", encoding="utf-8")
    calls = [ModelResponse.of_call("read_file", {"path": str(ok / "note.txt")})]
    if command:
        run = {"command": "echo done", "folder": str(ok)}
        calls.append(ModelResponse.of_call("run_command", run))
    h = harness(
        [*calls, ModelResponse.of_text("Done.")], extra=shell.shell_tools(lambda: [str(ok)])
    )
    database = tmp_path / "chats.db"
    session = _chats(h, database)
    _run(h, "read the note", asks=command)
    assert _marks(h) == marks
    read, *ran = _answers(h)
    assert "remember the milk" in read
    assert [answer.startswith("The command finished") for answer in ran] == [True] * command
    session.close()

    reopened = harness([])
    session = _chats(reopened, database)
    session.restore()
    assert _marks(reopened) == marks
    session.new()
    assert _marks(reopened) == (False, False, False)
    session.close()


def test_saving_a_chat_that_is_not_open_keeps_its_read_mark(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    session = ChatSession(
        store, emit=lambda m, p: None, load_history=lambda *saved: None, busy=lambda: False
    )
    messages = [Message("user", "hi")]
    known, unknown = store.create("known"), store.create("unknown")
    store.save_history(known, messages, read_text=False)
    session.save_history(messages, known)
    session.save_history(messages, unknown)
    assert (store.read_text(known), store.read_text(unknown)) == (False, True)
    session.close()
