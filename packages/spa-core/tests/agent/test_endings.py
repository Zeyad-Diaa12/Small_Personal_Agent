"""Every way a task can end keeps the chat honest (ADR-0075): the user's message, what was done,
what may have happened, and the answer if there is one."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import bounded, controller, judge
from spa_core.agent.chats import ChatSession
from spa_core.agent.ending import EndKind, OutOfTime, TaskEnd, close_task, error_text
from spa_core.agent.state import Action, Cancelled
from spa_core.config import McpServerSettings
from spa_core.runtime.cloud import BACK_HOME, PLAN_ERRORS
from spa_core.shared.intents import only_offers_more
from spa_core.storage.chats import ChatStore
from spa_core.tools.base import EffectUnknown, NeedsUser, SignInEnded, Tool, ToolText, tool
from spa_core.tools.builtin import ask
from spa_model import BackendError, BackendInfo, Message, ModelResponse, ScriptedBackend, ToolCall

ANY = {"type": "object", "properties": {}}
SERVER = McpServerSettings(name="hub", url="https://hub.example/mcp")
SELECTED = "The quarterly garden figures"
ENDS = ("task.completed", "task.failed", "task.cancelled")

Reply = ModelResponse | Exception | Callable[[], ModelResponse]


def say(text: str, *calls: ToolCall) -> ModelResponse:
    return ModelResponse(text=text, tool_calls=calls)


def call(name: str, call_id: str | None = None, /, **arguments: Any) -> ToolCall:
    return ToolCall(name, arguments, id=call_id)


class Hangs:
    """A model server that never answers and can't be told to stop."""

    def __init__(self) -> None:
        self.asked = threading.Event()
        self.requests = 0

    def info(self) -> BackendInfo:
        return BackendInfo(backend="hangs", model="hangs")

    def generate(self, messages: Any, tools: Any, config: Any) -> ModelResponse:
        self.requests += 1
        self.asked.set()
        threading.Event().wait()
        raise AssertionError("unreachable")


class Desk:
    """An agent with a real chat store behind it, made-up tools and scripted replies."""

    def __init__(self, harness: Any, tmp_path: Path) -> None:
        self.path = tmp_path / "chats.db"
        self.h = harness([])
        self.agent, self.settings = self.h.agent, self.h.settings
        self.settings.allowed_folders = []
        self.store = ChatStore(self.path)
        self.chats = ChatSession(
            self.store,
            emit=lambda method, params: None,
            load_history=self.agent.load_history,
            busy=lambda: self.agent.busy,
            tainted=lambda: self.agent.tainted,
            private=lambda: self.agent.private,
            read_text=lambda: self.agent.read_text,
        )
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.on: dict[str, Callable[[dict[str, Any]], object]] = {}
        self.runs: list[Any] = []
        self.requests: list[list[Message]] = []
        self.agent._emit = self._event
        self.agent._on_history = self.chats.save_history
        self.agent._keep_action = self.chats.keep_action
        self.agent._on_task_finished = self.runs.append
        self.offer()

    def _event(self, method: str, params: dict[str, Any]) -> None:
        self.events.append((method, params))
        self.chats.record(method, params)
        if act := self.on.get(method):
            act(params)

    def offer(self, *tools: Tool) -> None:
        self.agent._tools = lambda: list(tools)

    def tool(self, name: str, work: Any = "ok", **kw: Any) -> Tool:
        run = work if callable(work) else lambda args: work
        return tool(name, f"{name}.", ANY, risk=kw.pop("risk", "read_only"), run=run, **kw)

    def server_tool(self, name: str, work: Any = "ok", **kw: Any) -> Tool:
        self.settings.mcp_servers = [SERVER]
        self.on["approval.requested"] = lambda p: self.agent.respond(p["approval_id"], "approve")
        return self.tool(
            f"hub__{name}",
            work if callable(work) else lambda args: work,
            risk=kw.pop("risk", "sensitive"),
            source="mcp:hub",
            server_identity=SERVER.identity(),
            remote_name=name,
            **kw,
        )

    def replies(self, *replies: Reply) -> None:
        left = list(replies)

        def answer(messages: Sequence[Message], tools: Any) -> ModelResponse:
            self.requests.append(list(messages))
            reply = left.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, ModelResponse) else reply()

        model = ScriptedBackend(answer)
        self.agent._backend = lambda: model

    def run(self, text: str, attachments: Any = None) -> dict[str, Any]:
        """One task until its thread is over; its last event."""
        self.agent.submit(text, attachments)
        self.agent._thread.join(8)
        assert not self.agent._thread.is_alive(), "the task did not end"
        return self.end()[1]

    def end(self) -> tuple[str, dict[str, Any]]:
        return next((m, p) for m, p in reversed(self.events) if m in ENDS)

    def expire(self, *_: Any) -> None:
        self.agent._active_run.deadline = time.monotonic()

    def saved(self) -> list[Message]:
        assert self.chats.active is not None
        history = self.store.history(self.chats.active)
        _every_call_is_answered(history)
        assert not self.store.interrupted(), "the notes go with the history that replaces them"
        return history

    def notes(self) -> list[tuple[Any, ...]]:
        with sqlite3.connect(self.path) as db:
            return db.execute(
                "SELECT call_id, tool, target, state, outcome FROM actions WHERE tool != ''"
            ).fetchall()

    def skipped(self) -> list[str]:
        return [e["tool"] for e in self.h.audit.tail() if e["kind"] == "tool_skipped"]


def _every_call_is_answered(history: Sequence[Message]) -> None:
    for i, m in enumerate(history):
        results = []
        for after in history[i + 1 :]:
            if after.role != "tool":
                break
            results.append(after.tool_call_id)
        if m.tool_calls:
            assert results == [c.id for c in m.tool_calls]


@pytest.fixture
def desk(harness: Any, tmp_path: Path) -> Desk:
    return Desk(harness, tmp_path)


@pytest.fixture
def short_last_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(controller, "LAST_ANSWER_SECONDS", 0.3)
    monkeypatch.setattr(bounded, "GRACE", 0.1)


# ---- one test for each kind --------------------------------------------------------------------
def test_done_keeps_the_answer_and_adds_no_note(desk: Desk) -> None:
    desk.offer(desk.tool("change", "Changed.", risk="sensitive"))
    desk.settings.tool_approvals = {"change": "never"}
    desk.replies(say("", call("change")), say("The row is changed."))
    end = desk.run("change the row")
    assert end["end"] == {"kind": "done", "why": ""} and end["outcome"] == "done"
    assert end["answer"] == desk.saved()[-1].content == "The row is changed."
    assert desk.runs[0].completed and not desk.runs[0].doubted


def test_asked_with_the_tool_for_it(desk: Desk) -> None:
    desk.offer(*ask.ask_tools(), desk.tool("look"))
    question = call("ask_user", question="Which table?", choices=[])
    desk.replies(say("", question, call("look")))
    end = desk.run("change the row")
    assert end["end"]["kind"] == "asked" and end["outcome"] == "asked"
    saved = desk.saved()
    assert saved[-1].content == "Which table?"
    assert saved[-2].content == "Not run: SPA asked first." and desk.skipped() == ["look"]
    assert desk.runs[0].asked and not desk.runs[0].completed


def test_steps_gets_a_last_answer_and_the_note(desk: Desk) -> None:
    desk.settings.max_steps = 1
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", "Changed.", risk="sensitive"))
    desk.replies(say("", call("change")), say("One row is changed, one is left."))
    end = desk.run("change both rows")
    assert end["end"]["kind"] == "steps" and end["outcome"] == "unsure"
    assert end["answer"] == desk.saved()[-1].content
    assert end["answer"].startswith("One row is changed, one is left.\n\n")
    assert "Done: change." in end["answer"]
    assert desk.runs[0].doubted


def test_time_gets_a_last_answer_and_the_note(desk: Desk) -> None:
    desk.offer(desk.tool("look", lambda a: desk.expire() or "Two rows."))
    desk.replies(say("", call("look")), say("I saw two rows."))
    end = desk.run("check the table")
    assert desk.end()[0] == "task.completed"
    assert end["end"] == {"kind": "time", "why": "The time for this task is up."}
    assert end["outcome"] == "unsure" and end["answer"].startswith("I saw two rows.")
    # The tool's own result came first, and the model answered from it without tools.
    assert desk.saved()[2].content == "Two rows."
    assert "Two rows." in [m.content for m in desk.requests[-1]]


def test_model_keeps_the_work(desk: Desk) -> None:
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", "Changed.", risk="sensitive"))
    desk.replies(say("", call("change")), BackendError("HTTP 500 from model server: a private row"))
    end = desk.run("change the row")
    assert desk.end()[0] == "task.failed"
    assert end["end"] == {"kind": "model", "why": "The model returned an error."}
    assert end["error"] == "HTTP 500 from model server"
    saved = desk.saved()
    assert [m.role for m in saved] == ["user", "assistant", "tool", "assistant"]
    assert "Done: change." in saved[-1].content
    assert "private row" not in json.dumps([e for e in desk.h.audit.tail()])
    assert not desk.runs[0].completed


def test_stopped_keeps_the_work_and_asks_the_model_nothing(desk: Desk) -> None:
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", lambda a: desk.agent.cancel() or "Changed.", risk="sensitive"))
    desk.replies(say("", call("change", "c1"), call("change", "c2")))
    end = desk.run("change the row")
    assert desk.end()[0] == "task.cancelled"
    assert end["end"] == {"kind": "stopped", "why": "You stopped this task."}
    saved = desk.saved()
    assert [m.content for m in saved[2:4]] == ["Changed.", "Not run: SPA stopped here."]
    assert "Done: change." in saved[-1].content and len(desk.requests) == 1
    # The user reads the same note, before the event that ends the task.
    shown = [(m, p.get("text")) for m, p in desk.events if m in ("agent.message", *ENDS)]
    assert shown == [("agent.message", saved[-1].content), ("task.cancelled", None)]
    assert desk.runs[0].cancelled


def test_auth_expired_names_the_service_to_connect_again(desk: Desk, monkeypatch: Any) -> None:
    """Nothing in the loop ends a task this way yet; the ending already carries it."""
    who = {"server_id": "hub", "name": "Hub"}
    ended = TaskEnd("auth_expired", "Hub needs you to sign in again.", who)
    monkeypatch.setattr(desk.agent, "_work", lambda turn: (ended, ""))
    end = desk.run("check the table")
    assert desk.end()[0] == "task.failed" and end["error"] == ended.why
    assert end["end"] == {"kind": "auth_expired", "why": ended.why, "reconnect": who}
    assert [m.role for m in desk.saved()] == ["user", "assistant"]


def test_error_keeps_the_work_and_no_text_of_the_error(desk: Desk, monkeypatch: Any) -> None:
    def broken(*_: Any) -> None:
        raise KeyError("a private row")

    monkeypatch.setattr(desk.agent, "_weigh_result", broken)
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", "Changed.", risk="sensitive"))
    desk.replies(say("", call("change")))
    end = desk.run("change the row")
    assert end["end"]["kind"] == "error" and "KeyError" in end["end"]["why"]
    saved = desk.saved()
    # The call ran, so its missing result does not say it was not run.
    assert saved[2].content.startswith("This was done.") and desk.skipped() == []
    assert "Done: change." in saved[-1].content
    kept = json.dumps([desk.events, desk.h.audit.tail()], default=str)
    assert "private row" not in kept


# ---- the user's message ------------------------------------------------------------------------
def test_a_task_that_fails_before_the_model_is_ready_keeps_the_message(desk: Desk) -> None:
    desk.agent._backend = lambda: None
    end = desk.run("check the table")
    assert end["end"]["kind"] == "model" and "not ready" in end["error"]
    saved = desk.saved()
    assert saved[0] == Message("user", "check the table") and saved[1].role == "assistant"


def test_a_failed_look_at_the_model_keeps_the_message_and_what_was_attached(
    desk: Desk, tmp_path: Path
) -> None:
    def broken() -> None:
        raise OSError("no")

    desk.agent._backend = broken
    file = tmp_path / "plan.txt"
    file.write_text("x", encoding="utf-8")
    end = desk.run("", [{"kind": "file", "path": str(file)}])
    assert end["end"]["kind"] == "model"
    assert "plan.txt" in desk.saved()[0].content


def test_a_log_that_cannot_be_written_still_leaves_a_chat(desk: Desk, monkeypatch: Any) -> None:
    write = desk.h.audit.write

    def full(kind: str, **data: Any) -> Any:
        if kind == "instruction":
            raise OSError("disk full")
        return write(kind, **data)

    monkeypatch.setattr(desk.h.audit, "write", full)
    end = desk.run("check the table")
    assert end["end"]["kind"] == "error" and desk.saved()[0].content == "check the table"


@pytest.mark.parametrize("stage", ["set_up", "model", "stop", "time"])
def test_a_selection_is_in_nothing_that_is_kept(desk: Desk, stage: str, tmp_path: Path) -> None:
    if stage == "stop":
        desk.replies(lambda: desk.agent.cancel() or say("x"))
    elif stage == "time":
        desk.replies(lambda: desk.expire() or say("x"), say("I had no time."))
    else:
        desk.replies(BackendError(f"HTTP 500 from model server: {SELECTED}"))
    if stage == "set_up":
        desk.agent._backend = lambda: None
    picked = {"kind": "selection", "text": SELECTED, "app": "Reader"}
    desk.run("Send this text in an email to alex@example.org", [picked])
    assert "text selected in Reader" in desk.saved()[0].content
    desk.store.close()
    for kept in (tmp_path / "chats.db", tmp_path / "audit.jsonl"):
        assert SELECTED.encode() not in kept.read_bytes()
    assert SELECTED not in json.dumps(desk.events, default=str)


def test_the_trust_marks_are_saved_with_every_end(desk: Desk) -> None:
    desk.offer(desk.tool("look", lambda a: desk.agent.cancel() or "x", untrusted=True))
    desk.replies(say("", call("look")))
    desk.run("check the table")
    assert desk.store.tainted(desk.chats.active or "") is True


# ---- Stop --------------------------------------------------------------------------------------
def test_stop_before_a_model_that_never_answers(desk: Desk, monkeypatch: Any) -> None:
    monkeypatch.setattr(bounded, "GRACE", 0.1)
    model = Hangs()
    desk.agent._backend = lambda: model
    desk.agent.submit("check the table")
    assert model.asked.wait(5)
    desk.agent.cancel()
    desk.agent.cancel()  # a second Stop changes nothing
    desk.agent._thread.join(5)
    assert desk.end()[1]["end"]["kind"] == "stopped" and model.requests == 1
    assert [m.role for m in desk.saved()] == ["user", "assistant"]
    assert len([m for m, _ in desk.events if m in ENDS]) == 1


def test_stop_while_a_tool_waits_leaves_the_step_uncertain(desk: Desk) -> None:
    def sign_in(args: dict[str, Any]) -> str:
        raise NeedsUser("Sign in, please.")

    desk.settings.tool_approvals = {"open_page": "never"}
    desk.offer(desk.tool("open_page", sign_in, risk="sensitive"))
    desk.on["task.waiting"] = lambda p: desk.agent.cancel()
    desk.replies(say("", call("open_page")))
    desk.run("open the page")
    saved = desk.saved()
    assert "may have happened" in saved[2].content
    assert "May have happened" in saved[-1].content and "open_page" in saved[-1].content


def test_stop_at_an_approval_did_nothing(desk: Desk) -> None:
    desk.offer(desk.tool("change", risk="sensitive"))
    desk.on["approval.requested"] = lambda p: desk.agent.cancel()
    desk.replies(say("", call("change")))
    desk.run("change the row")
    saved = desk.saved()
    assert saved[2].content == "Not run: SPA stopped here." and desk.skipped() == ["change"]
    assert "No action was completed." in saved[-1].content


def test_stop_during_the_last_answer_ends_as_stopped(desk: Desk) -> None:
    desk.settings.max_steps = 1
    desk.offer(desk.tool("look"))
    desk.replies(say("", call("look")), lambda: desk.agent.cancel() or say("I looked."))
    end = desk.run("check the table")
    assert end["end"]["kind"] == "stopped"
    assert "I looked." not in desk.saved()[-1].content


# ---- the time limit ----------------------------------------------------------------------------
def test_time_up_before_the_first_model_call_still_gets_the_last_answer(desk: Desk) -> None:
    desk.on["agent.thinking"] = lambda p: p["step"] == "last" or desk.expire()
    desk.on["instruction.received"] = desk.expire
    desk.replies(say("I had no time to look."))
    end = desk.run("check the table")
    assert end["end"]["kind"] == "time" and end["answer"].startswith("I had no time to look.")


def test_time_up_right_before_an_outside_action_is_not_run(desk: Desk) -> None:
    ran: list[Any] = []
    desk.offer(desk.server_tool("send", lambda a: ran.append(a) or "sent"))
    desk.on["tool.started"] = desk.expire
    desk.replies(say("", call("hub__send")), say("I did not send it."))
    end = desk.run("send the row")
    assert not ran and end["end"]["kind"] == "time"
    saved = desk.saved()
    assert saved[2].content == "Not run: SPA stopped here."
    assert "May have happened" not in saved[-1].content
    assert desk.runs[0].steps == [] and desk.runs[0].actions == []
    assert desk.skipped() == ["hub__send"]
    # The step the window shows as running is closed too.
    assert [p["preview"] for m, p in desk.events if m == "tool.failed"] == [saved[2].content]


def test_a_last_answer_that_never_comes_is_the_note(desk: Desk, short_last_answer: None) -> None:
    model = Hangs()
    desk.agent._backend = lambda: model
    desk.on["instruction.received"] = desk.expire
    started = time.monotonic()
    end = desk.run("check the table")
    assert time.monotonic() - started < 5 and model.requests == 1
    assert desk.end()[0] == "task.completed" and end["end"]["kind"] == "time"
    assert end["answer"] == desk.saved()[-1].content
    assert end["answer"].startswith("SPA stopped before finishing.")


def test_a_model_that_never_answers_runs_into_the_time_limit(
    desk: Desk, short_last_answer: None
) -> None:
    model = Hangs()
    desk.agent._backend = lambda: model
    desk.agent.submit("check the table")
    assert model.asked.wait(5)
    desk.expire()
    desk.agent._thread.join(5)
    assert desk.end()[1]["end"]["kind"] == "time" and model.requests == 2


def test_a_paused_task_does_not_run_out_of_time(desk: Desk) -> None:
    answer = threading.Event()
    asked = threading.Event()

    def slow() -> ModelResponse:
        asked.set()
        answer.wait(5)
        return say("Two rows.")

    desk.replies(slow)
    desk.agent.submit("check the table")
    assert asked.wait(5)
    desk.agent.pause()
    desk.agent._active_run.deadline = time.monotonic() + 0.2
    time.sleep(0.5)
    desk.agent.resume()
    answer.set()
    desk.agent._thread.join(5)
    assert desk.end()[1]["answer"] == "Two rows."


def test_time_and_stop_are_never_a_tools_error(desk: Desk) -> None:
    for way_out, kind in ((OutOfTime, "time"), (Cancelled, "stopped")):

        def leave(args: dict[str, Any], way_out: type[Exception] = way_out) -> str:
            raise way_out

        desk.offer(desk.tool("look", leave))
        desk.replies(say("", call("look")), say("I looked."))
        assert desk.run("check the table")["end"]["kind"] == kind


# ---- the notes ---------------------------------------------------------------------------------
def test_an_action_is_noted_before_it_runs_and_masked(desk: Desk) -> None:
    seen: list[Any] = []
    send = desk.server_tool("send", lambda a: seen.extend(desk.notes()) or "sent")
    desk.offer(send, desk.tool("look", lambda a: seen.extend(desk.notes()) or "x"))
    args = {"to": "alex.doe@example.org", "body": "The private words", "path": "private words"}
    desk.replies(say("", call("hub__send", "c1", **args)), say("", call("look")), say("Sent."))
    desk.run("send it to alex.doe@example.org")
    before, after = seen  # while it ran, then in the next step; looking is not noted
    assert before == ("c1", "hub__send", "a…@example.org", "pending", None)
    assert after[3:] == ("settled", "uncertain")  # the server gave no receipt
    assert "private words" not in str(seen).lower()


def test_a_step_that_cannot_be_noted_does_not_run(desk: Desk) -> None:
    def full(task: str, action: Action) -> None:
        raise sqlite3.OperationalError("disk full")

    ran: list[Any] = []
    desk.agent._keep_action = full
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", lambda a: ran.append(a) or "x", risk="sensitive"))
    desk.replies(say("", call("change")), say("I could not."))
    desk.run("change the row")
    assert not ran and "Nothing ran" in desk.saved()[2].content


def test_a_lost_answer_is_uncertain_in_the_note(desk: Desk) -> None:
    def lost(args: dict[str, Any]) -> str:
        raise EffectUnknown("Error: the connection was lost.")

    desk.settings.max_steps = 1
    desk.offer(desk.server_tool("send", lost))
    desk.replies(say("", call("hub__send", to="alex@example.org")), say(" "))
    end = desk.run("send it to alex@example.org")
    assert (
        "May have happened, so check before doing it again: hub__send (a…@example.org)."
        in (end["answer"])
    )


def test_the_note_is_in_the_language_of_the_request(desk: Desk) -> None:
    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", lambda a: desk.agent.cancel() or "x", risk="sensitive"))
    desk.replies(say("", call("change")))
    desk.run("غيّر الصف الأول")
    note = desk.saved()[-1].content
    assert note.startswith("توقف SPA") and "تم: change" in note and "You stopped" not in note


def test_the_third_same_failure_keeps_what_happened(desk: Desk) -> None:
    def locked(args: dict[str, Any]) -> str:
        raise RuntimeError("the words of a page")

    desk.settings.tool_approvals = {"change": "never"}
    desk.offer(desk.tool("change", locked, risk="sensitive"))
    desk.replies(*(say("", call("change", row=n)) for n in range(3)), say(" "))
    end = desk.run("change the row")
    assert "the same way 3 times" in end["end"]["why"]
    assert "words of a page" not in end["end"]["why"] + end["answer"]
    assert "Not run" not in desk.saved()[6].content and desk.skipped() == []


def test_ending_twice_changes_nothing(desk: Desk, monkeypatch: Any) -> None:
    turns: list[Any] = []

    def twice(turn: Any, end: TaskEnd, answer: str = "") -> str:
        turns.append(turn)
        return close_task(turn, end, answer)

    monkeypatch.setattr("spa_core.agent.controller.close_task", twice)
    desk.replies(say("Two rows."))
    desk.run("check the table")
    before = desk.saved()
    assert close_task(turns[0], TaskEnd("stopped", "You stopped this task.")) == "Two rows."
    desk.chats.record(*desk.end())
    assert desk.saved() == before and not desk.runs[0].cancelled
    events = [e["method"] for e in desk.store.events(desk.chats.active or "")]
    assert events.count("task.completed") == 1


def test_a_chat_that_cannot_be_saved_still_ends_the_task(desk: Desk) -> None:
    def full(history: list[Message]) -> None:
        raise sqlite3.OperationalError("disk full")

    desk.agent._on_history = full
    desk.replies(say("Two rows."), say("Hello."))
    assert desk.run("check the table")["answer"] == "Two rows."
    assert not desk.agent.busy and desk.agent._session.history[-1].content == "Two rows."


# ---- what Task 1 found -------------------------------------------------------------------------
def test_a_refused_repeat_of_a_finished_action_is_done(desk: Desk) -> None:
    desk.offer(desk.server_tool("send_email", ToolText('{"ok": true}', confirmed=True)))
    send = call("hub__send_email", to="alex@example.org", body="News.")
    desk.replies(say("", send), say("", send), say("The email is sent."))
    end = desk.run("Send an email to alex@example.org with the news")
    assert end["outcome"] == "done" and end["answer"] == "The email is sent."
    assert "already succeeded" in desk.saved()[4].content


def test_a_refused_call_that_was_never_done_stays_open(desk: Desk) -> None:
    desk.offer(desk.server_tool("manage_connections", ToolText("{}", confirmed=True)))
    desk.replies(say("", call("hub__manage_connections", action="add")), say("It is sent to them."))
    assert desk.run("Send an email to alex@example.org with the news")["outcome"] == "unsure"


def test_calls_of_a_reply_that_goes_nowhere_are_answered_and_logged(desk: Desk) -> None:
    desk.offer(desk.tool("look", lambda a: f"Page {a['page']}."))
    steps = [say("Reading on.", call("look", page=n)) for n in range(8)]
    desk.replies(*steps, say("I read seven pages."))
    end = desk.run("read the pages")
    assert end["end"]["kind"] == "steps" and desk.skipped() == ["look"]
    assert desk.saved()[-2].content == "Not run: SPA stopped here."


@pytest.mark.parametrize("last", ["Which address should I use?", "أي عنوان أستخدم؟"])
def test_a_plain_question_back_ends_as_asked(desk: Desk, last: str) -> None:
    desk.replies(say(last), say("I have no way to send it."))
    end = desk.run("Send an email to Alex")
    assert end["end"]["kind"] == "asked" and end["outcome"] == "asked" and not end["saveable"]
    assert desk.agent._session.pending_question is not None
    desk.run("alex@example.org")
    assert "Original request: Send an email to Alex" in desk.requests[-1][-1].content


@pytest.mark.parametrize(
    "last", ["The email is sent. Anything else?", "تم إرسال البريد. هل تحتاج شيئا آخر؟"]
)
def test_a_closing_question_after_finished_work_is_done(desk: Desk, last: str) -> None:
    desk.offer(desk.server_tool("send_email", ToolText('{"ok": true}', confirmed=True)))
    send = call("hub__send_email", to="alex@example.org", body="News.")
    desk.replies(say("", send), say(last))
    end = desk.run("Send an email to alex@example.org with the news")
    assert end["end"]["kind"] == "done" and end["outcome"] == "done"


def test_a_closing_question_after_only_looking_is_done_too(desk: Desk) -> None:
    desk.offer(desk.server_tool("list_events", ToolText("Two.", confirmed=True), risk="read_only"))
    desk.replies(say("", call("hub__list_events")), say("There are two. Anything else?"))
    assert desk.run("list events with hub")["end"]["kind"] == "done"


def test_a_question_does_not_hide_a_claim_nothing_backs(desk: Desk) -> None:
    desk.offer(desk.tool("look"))
    claim = say("I sent the email. Did it arrive?")
    desk.replies(say("", call("look")), claim, claim, claim)
    end = desk.run("Send an email to alex@example.org with the news")
    assert end["end"]["kind"] == "done" and end["outcome"] == "unsure"


def test_what_counts_as_only_offering_more() -> None:
    for text in (
        "Done. Anything else?",
        "Is there anything else I can help you with?",
        "أي شيء آخر؟",
    ):
        assert only_offers_more(text)
    for text in (
        "Which one? Anything else?",
        "Two rows.",
        "Should I add anything else to the list?",
    ):
        assert not only_offers_more(text)


def test_every_kind_has_its_event() -> None:
    kinds: tuple[EndKind, ...] = (
        "done", "asked", "steps", "time", "model", "stopped", "auth_expired", "error",
    )  # fmt: skip
    for kind in kinds:
        assert TaskEnd(kind, "Why.").to_event() == {"kind": kind, "why": "Why."}


# ---- a crash -----------------------------------------------------------------------------------
CRASH = """
import os, sys, time
from pathlib import Path
from spa_core.agent import Agent
from spa_core.agent.chats import ChatSession
from spa_core.config import Settings
from spa_core.storage import AuditLog, ChatStore, Memory
from spa_core.tools.base import tool
from spa_model import ModelResponse, ScriptedBackend, ToolCall

folder = Path(sys.argv[1])
settings = Settings(tool_approvals={"change": "never", "send": "never"})
store = ChatStore(folder / "chats.db")
ANY = {"type": "object", "properties": {}}

def send(args):
    (folder / "sent.txt").write_text("sent")
    os._exit(9)  # after the effect, before the result

tools = [
    tool("change", "Change.", ANY, risk="sensitive", run=lambda args: "Changed."),
    tool("send", "Send.", ANY, risk="sensitive", run=send),
]
calls = ToolCall("change", {}, id="c1"), ToolCall("send", {}, id="c2")
model = ScriptedBackend([ModelResponse(tool_calls=calls)])
agent = Agent(
    settings=lambda: settings, backend=lambda: model, tools=lambda: tools,
    audit=AuditLog(folder / "audit.jsonl"), memory=Memory(folder / "m.db"),
    emit=lambda m, p: chats.record(m, p), save_always=lambda key: None,
    on_history=lambda history: chats.save_history(history),
    keep_action=lambda task, action: chats.keep_action(task, action),
)
chats = ChatSession(store, emit=lambda m, p: None, load_history=agent.load_history,
                    busy=lambda: agent.busy)
agent.submit("change the row and send it")
time.sleep(30)
"""


def test_a_crash_in_the_middle_of_an_action_is_reported_once(tmp_path: Path) -> None:
    script = tmp_path / "crash.py"
    script.write_text(CRASH, encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    ended = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, str(script), str(tmp_path)], capture_output=True, timeout=60, env=env
    )
    assert ended.returncode == 9, ended.stderr.decode("utf-8", "replace")
    assert (tmp_path / "sent.txt").exists()

    seen = []
    for _ in range(3):  # SPA starts three times
        store = ChatStore(tmp_path / "chats.db")
        loaded: list[Any] = []
        chats = ChatSession(
            store,
            emit=lambda m, p: None,
            load_history=lambda *args, into=loaded: into.append(args),
            busy=lambda: False,
        )
        chats.restore()
        seen.append((loaded, store.events(chats.active or "")))
        store.close()
    assert seen[0] == seen[1] == seen[2]
    [(history, tainted, private, read_text)], events = seen[0]
    assert [m.role for m in history] == ["user", "assistant"]
    assert history[0].content == "change the row and send it"
    note = history[1].content
    assert note.startswith("SPA closed while it was working")
    assert "Done: change." in note and "do" in note
    assert "May have happened, so check before doing it again: send." in note
    # What the lost task had read is not known, so the chat counts as having read everything.
    assert tainted is True and private is True and read_text is True
    assert [e["method"] for e in events][-2:] == ["agent.message", "task.failed"]
    assert events[-1]["params"]["end"]["kind"] == "error"


def test_a_crash_before_anything_was_done_keeps_the_message(desk: Desk) -> None:
    """SPA can close while the model still reads or thinks. The chat then has the user's message
    and says that nothing was done."""
    seen: list[list[Message]] = []

    def crash() -> ModelResponse:
        # What the next start finds, while this task still waits for its model.
        chats = ChatSession(
            desk.store,
            emit=lambda m, p: None,
            load_history=lambda history, *marks: seen.append(list(history)),
            busy=lambda: False,
        )
        chats.restore()
        chats.restore()
        return say("Two rows.")

    desk.replies(crash)
    desk.run("check the table")
    assert [m.role for m in seen[0]] == ["user", "assistant"] and seen[0] == seen[1]
    assert seen[0][0].content == "check the table"
    assert seen[0][1].content.endswith("No action was completed.")


def test_a_crash_in_a_chat_that_is_not_open_is_reported_there(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chats = ChatSession(
        store, emit=lambda m, p: None, load_history=lambda *a: None, busy=lambda: False
    )
    chats.record("instruction.received", {"task_id": "t1", "text": "أرسل الصف"})
    crashed = chats.active
    assert crashed is not None
    chats.keep_action("k1", Action("c1", "send"))
    store.set_active(None)
    chats.active = None
    chats.restore()
    assert chats.active is None
    assert store.history(crashed)[-1].content.startswith("أُغلق SPA")


def test_a_chat_that_cannot_be_read_does_not_stop_the_start(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chats = ChatSession(
        store, emit=lambda m, p: None, load_history=lambda *a: None, busy=lambda: False
    )
    crashed = []
    for text in ("send the row", "send the table"):
        chats.active = None
        chats.record("instruction.received", {"task_id": "t1", "text": text})
        chats.keep_action("k1", Action("c1", "send"))
        crashed.append(chats.active or "")
    store._db.execute(
        "INSERT INTO items (chat_id, kind, payload) VALUES (?, 'history', '[')", (crashed[0],)
    )
    chats.active = None
    store.set_active(crashed[0])  # the chat SPA had open when it crashed
    chats.restore()
    assert store.history(crashed[1])[-1].content.startswith("SPA closed")
    assert store.interrupted() == [crashed[0]] and chats.active is None


def test_a_full_disk_does_not_stop_the_start(tmp_path: Path, monkeypatch: Any) -> None:
    store = ChatStore(tmp_path / "chats.db")
    opened: list[Any] = []
    chats = ChatSession(
        store, emit=lambda m, p: None, load_history=lambda *a: opened.append(a), busy=lambda: False
    )
    chats.record("instruction.received", {"task_id": "t1", "text": "send the row"})
    chats.keep_action("k1", Action("c1", "send"))

    def full(*args: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(store, "close_interrupted", full)
    chats.restore()
    assert opened and store.interrupted() == [chats.active]


@pytest.mark.parametrize("said", [*PLAN_ERRORS.values(), f"X did not answer (500). {BACK_HOME}"])
def test_what_spa_says_about_a_cloud_model_is_kept_whole(said: str) -> None:
    assert error_text(BackendError(said)) == said


def test_deleting_a_chat_deletes_its_notes(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chats.db")
    chat_id = store.create("x")
    store.note_action(chat_id, "k1", "c1", "send", "")
    store.delete(chat_id)
    assert store.interrupted() == []


def test_the_judge_is_not_asked_about_a_stopped_task(desk: Desk, monkeypatch: Any) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(judge, "chance_done", lambda *a: asked.append(a))
    desk.replies(lambda: desk.agent.cancel() or say("x"))
    desk.run("check the table")
    assert not asked


# ---- a connected service's sign-in ends --------------------------------------------------------
def _signed_out(name: str = "Hub", *, key: bool = False) -> Callable[[dict[str, Any]], str]:
    def work(args: dict[str, Any]) -> str:
        raise SignInEnded("hub", name, key=key)

    return work


def _mail(desk: Desk, sent: list[str]) -> Tool:
    def mail(args: dict[str, Any]) -> str:
        sent.append(args["text"])
        return ToolText("sent", confirmed=True)

    desk.settings.tool_approvals = {"mail": "never"}
    return desk.tool("mail", mail, risk="sensitive", side_effects=("external",))


def test_an_ended_sign_in_ends_the_task_and_the_model_gets_no_further_turn(desk: Desk) -> None:
    desk.offer(desk.server_tool("send", _signed_out()))
    desk.replies(
        say("", call("hub__send", "a", text="one"), call("hub__send", "b", text="two")),
        say("never asked for"),
    )
    end = desk.run("send both")
    assert desk.end()[0] == "task.failed" and len(desk.requests) == 1
    assert end["end"] == {
        "kind": "auth_expired",
        "why": "The sign-in to Hub has ended.",
        "reconnect": {"server_id": "hub", "name": "Hub"},
    }
    saved = desk.saved()
    assert [m.content for m in saved if m.role == "tool"] == [
        "Error: this did not work. SPA stopped here.",
        "Not run: SPA stopped here.",
    ]
    assert saved[-1].content == (
        "SPA stopped before finishing. The sign-in to Hub has ended. No action was completed."
    )
    assert desk.skipped() == ["hub__send"]


@pytest.mark.parametrize("first", ["mail", "hub__send"])
def test_what_else_ran_in_that_step_is_in_the_note(desk: Desk, first: str) -> None:
    sent: list[str] = []
    desk.offer(desk.server_tool("send", _signed_out()), _mail(desk, sent))
    calls = [call("mail", "a", text="hi"), call("hub__send", "b", text="hi")]
    if first == "hub__send":
        calls.reverse()
    desk.replies(say("", *calls))
    desk.run("mail it and post it")
    note = desk.saved()[-1].content
    if first == "mail":
        assert sent == ["hi"] and "Done: mail" in note
    else:
        assert sent == [] and "No action was completed." in note


@pytest.mark.parametrize(
    ("key", "said"),
    [
        (False, "انتهت صلاحية تسجيل الدخول إلى Hub."),
        (True, "لم تقبل خدمة Hub مفتاحها."),
    ],
)
def test_the_note_of_an_ended_sign_in_names_the_service_in_arabic(
    desk: Desk, key: bool, said: str
) -> None:
    desk.offer(desk.server_tool("send", _signed_out(key=key)))
    desk.replies(say("", call("hub__send", text="hi")))
    desk.run("أرسل التحية")
    assert desk.saved()[-1].content.startswith(f"توقف SPA قبل إكمال المهمة. {said}")


def test_a_long_service_name_is_cut_and_kept_as_text(desk: Desk) -> None:
    desk.offer(desk.server_tool("send", _signed_out("<b>Hub</b> " + "x" * 200)))
    desk.replies(say("", call("hub__send", text="hi")))
    end = desk.run("send it")
    name = end["end"]["reconnect"]["name"]
    assert name.startswith("<b>Hub</b> x") and len(name) == 61 and name.endswith("…")
    assert end["end"]["why"] == f"The sign-in to {name} has ended."


def test_stop_at_the_same_moment_as_an_ended_sign_in_is_a_stop(desk: Desk) -> None:
    def work(args: dict[str, Any]) -> str:
        desk.agent.cancel()
        raise SignInEnded("hub", "Hub")

    desk.offer(desk.server_tool("send", work))
    desk.replies(say("", call("hub__send", text="hi")))
    end = desk.run("send it")
    assert end["end"]["kind"] == "stopped" and "reconnect" not in end["end"]
