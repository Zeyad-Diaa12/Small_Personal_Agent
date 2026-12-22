"""What a task leaves behind: the log keeps decisions and sizes, never keys (ADR-0073)."""

from __future__ import annotations

import json
import random
import string
import time
from pathlib import Path
from typing import Any

from spa_core.agent.chats import ChatSession
from spa_core.agent.learning import build_trace
from spa_core.agent.state import TaskRun
from spa_core.storage.chats import ChatStore
from spa_core.storage.redact import MARK, size_and_hash
from spa_core.tools.base import Tool, ToolFailed, object_schema
from spa_core.tools.builtin import shell
from spa_model import ModelResponse
from spa_model.types import ToolSpec

_LETTERS = string.ascii_letters + string.digits
KEY = "sk-" + "".join(random.Random(11).choices(_LETTERS, k=40))  # noqa: S311 - made up
PAGE_TEXT = f"Welcome to example.org\nYour key is {KEY}\nBye."


def _tool(name: str, run: Any, **marks: Any) -> Tool:
    spec = ToolSpec(name, f"The {name} tool.", object_schema([]))
    return Tool(spec=spec, risk="read_only", run=run, **marks)


def _chats(h: Any, database: Path) -> ChatSession:
    """The app's wiring: what the chat shows and keeps goes to the chat store."""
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


def _run(h: Any, text: str) -> None:
    """Run one task, saying yes to every card."""
    h.agent.submit(text)
    answered: set[str] = set()
    end = time.monotonic() + 30
    while time.monotonic() < end:
        for method, params in list(h.events):
            if method == "approval.requested" and params["approval_id"] not in answered:
                answered.add(params["approval_id"])
                h.agent.respond(params["approval_id"], "approve", "once")
            if method in ("task.completed", "task.failed") and not h.agent.busy:
                assert method == "task.completed", params
                return
        time.sleep(0.01)
    raise AssertionError(f"the task did not end: {h.methods()}")


def _entries(h: Any, kind: str) -> list[dict[str, Any]]:
    return [e for e in h.audit.tail(200) if e["kind"] == kind]


def test_a_key_that_is_read_written_printed_and_shown_is_never_kept(harness, tmp_path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    (ok / "settings.txt").write_text(f"name=Alex Doe\napi_key={KEY}\n", encoding="utf-8")
    page = _tool("show_page", lambda a: PAGE_TEXT, untrusted=True)
    command = {"command": f"cat '{ok / 'settings.txt'}'", "folder": str(ok)}
    h = harness(
        [
            ModelResponse.of_call("read_file", {"path": str(ok / "settings.txt")}),
            ModelResponse.of_call(
                "write_file", {"path": str(ok / "copy.txt"), "content": f"api_key={KEY}"}
            ),
            ModelResponse.of_call("run_command", command),
            ModelResponse.of_call("show_page", {}),
            ModelResponse.of_text(f"The key is {KEY}."),
        ],
        extra=[*shell.shell_tools(lambda: [str(ok)]), page],
    )
    chats = _chats(h, tmp_path / "chats.db")
    _run(h, "read the settings, copy the key, print it and show the page")

    log = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert KEY not in log
    chat = chats.active
    assert chat is not None
    kept = json.dumps(chats._store.events(chat), ensure_ascii=False)
    history = chats._store.history(chat)
    assert KEY not in kept
    assert KEY not in repr(history)
    database = b"".join(p.read_bytes() for p in tmp_path.glob("chats.db*"))
    assert KEY.encode() not in database
    assert MARK in kept  # something was there to hide
    # The tools did run: the chat shows their results, with the key masked.
    assert "Welcome to example.org" in kept

    results = {e["tool"]: e for e in _entries(h, "tool_result")}
    for name in ("read_file", "run_command", "show_page"):
        assert "result" not in results[name], name
        assert results[name]["result_chars"] > 0 and len(results[name]["result_hash"]) == 12
    assert results["write_file"]["result"].startswith("Wrote")


def test_a_result_with_no_mark_stays_as_text(harness) -> None:
    clock = _tool("tell", lambda a: "The meeting is at noon.")
    h = harness([ModelResponse.of_call("tell", {}), ModelResponse.of_text("Noon.")], extra=[clock])
    _run(h, "when is the meeting?")
    (result,) = _entries(h, "tool_result")
    assert result["result"] == "The meeting is at noon."
    assert "result_hash" not in result


def test_a_marked_result_is_kept_as_its_size_and_hash(harness) -> None:
    text = "Dear Alex,\nthe code is 4711."
    for marks in (
        {"untrusted": True},
        {"private": lambda a: True},
        {"reads_text": True},
        {"reads": lambda a: ["C:/somewhere/a.txt"]},
        {"repeats": True},
    ):
        look = _tool("look", lambda a: text, **marks)
        h = harness(
            [ModelResponse.of_call("look", {}), ModelResponse.of_text("Done.")], extra=[look]
        )
        _run(h, "look")
        result = _entries(h, "tool_result")[-1]
        assert "result" not in result, marks
        size = size_and_hash(text)
        assert (result["result_chars"], result["result_hash"]) == (size["chars"], size["hash"])
        assert "4711" not in json.dumps(result)


def test_an_error_from_outside_keeps_no_text(harness) -> None:
    def fail(a: dict[str, Any]) -> str:
        raise ToolFailed("Error: the site says your code 4711 is wrong")

    site = _tool("visit", fail, untrusted=True)
    h = harness(
        [ModelResponse.of_call("visit", {}), ModelResponse.of_text("It failed.")], extra=[site]
    )
    _run(h, "visit it")
    (result,) = _entries(h, "tool_result")
    assert result["ok"] is False and "result" not in result and "error" not in result
    assert result["error_category"] and result["result_hash"]
    assert "4711" not in json.dumps(result)


def test_an_error_spa_wrote_keeps_its_first_line(harness, tmp_path) -> None:
    (tmp_path / "ok").mkdir()
    missing = tmp_path / "ok" / "no-such.txt"
    h = harness(
        [
            ModelResponse.of_call("read_file", {"path": str(missing)}),
            ModelResponse.of_text("It is not there."),
        ],
    )
    _run(h, "read it")
    (result,) = _entries(h, "tool_result")
    assert result["ok"] is False and "result" not in result
    assert "no-such.txt" in result["error"] and "\n" not in result["error"]
    assert result["error_category"]


def test_an_unexpected_error_names_only_its_kind(harness) -> None:
    def fail(a: dict[str, Any]) -> str:
        raise ValueError("could not parse: the code is 4711")

    parse = _tool("parse", fail, reads=lambda a: ["C:/x.txt"])
    h = harness(
        [ModelResponse.of_call("parse", {}), ModelResponse.of_text("It failed.")], extra=[parse]
    )
    _run(h, "parse it")
    (result,) = _entries(h, "tool_result")
    assert result["error"] == "Error: ValueError"
    assert "4711" not in json.dumps(result)


def test_a_mark_that_raises_counts_as_set_and_the_task_goes_on(harness) -> None:
    ran: list[bool] = []

    def private(a: dict[str, Any]) -> bool:
        if ran:  # only after the run, when the policy has already decided
            raise RuntimeError("cannot tell")
        return False

    def run(a: dict[str, Any]) -> str:
        ran.append(True)
        return "secretive words 4711"

    odd = _tool("odd", run, private=private)
    h = harness([ModelResponse.of_call("odd", {}), ModelResponse.of_text("Done.")], extra=[odd])
    _run(h, "do it")
    (result,) = _entries(h, "tool_result")
    assert result["ok"] is True and "result" not in result
    assert "4711" not in json.dumps(result)
    assert h.agent.private is True


def test_the_live_card_of_a_result_is_scrubbed_but_the_approval_shows_the_call(
    harness, tmp_path
) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    command = {"command": f"echo {KEY}", "folder": str(ok)}
    h = harness(
        [ModelResponse.of_call("run_command", command), ModelResponse.of_text("Printed.")],
        extra=shell.shell_tools(lambda: [str(ok)]),
    )
    _run(h, "print it")
    card = h.wait_for("approval.requested")
    assert card["arguments"]["command"] == f"echo {KEY}"  # the user sees what will run
    finished = h.wait_for("tool.finished")
    assert KEY not in finished["preview"] and MARK in finished["preview"]
    (approval,) = _entries(h, "approval")
    assert approval["arguments"] == {"command": f"echo {MARK}", "folder": str(ok)}


def test_long_arguments_and_answers_are_kept_as_their_size(harness, tmp_path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    body = "line one\n" * 40
    answer = "Here is what it says.\n" + body.strip()
    h = harness(
        [
            ModelResponse.of_call("write_file", {"path": str(ok / "b.txt"), "content": body}),
            ModelResponse.of_text(answer),
        ],
    )
    _run(h, "write the body")
    (check,) = _entries(h, "tool_check")
    assert check["arguments"]["content"] == size_and_hash(body)
    assert check["arguments"]["path"] == str(ok / "b.txt")
    (done,) = _entries(h, "task_completed")
    assert done["answer"] == size_and_hash(answer)
    (instruction,) = _entries(h, "instruction")
    assert instruction["text"] == "write the body"


def test_a_call_that_cannot_run_keeps_no_argument_text(harness) -> None:
    plain = _tool("count", lambda a: "ok")
    plain.spec.input_schema.update(
        {"properties": {"n": {"type": "integer"}, "note": {"type": "string", "maxLength": 5}}}
    )
    long = "private words " * 30
    h = harness(
        [
            ModelResponse.of_call("count", {"n": KEY, "note": long}),
            ModelResponse.of_call("count", {"n": 1, "note": long}),
            ModelResponse.of_text("No."),
        ],
        extra=[plain],
    )
    _run(h, "count")
    refused = _entries(h, "tool_invalid")
    assert len(refused) == 2
    text = json.dumps(refused)
    assert KEY not in text and "private words private" not in text


def test_no_entry_about_a_write_holds_the_key(harness, tmp_path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    call = ModelResponse.of_call(
        "write_file", {"path": str(ok / "key.txt"), "content": f"api_key={KEY}"}
    )
    h = harness([call, call, call, ModelResponse.of_text("Done.")])
    _run(h, "write the file")
    kinds = {e["kind"] for e in h.audit.tail(200)}
    assert {"tool_check", "approval", "tool_result", "tool_refused"} <= kinds
    assert KEY not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")


def test_what_a_task_teaches_is_scrubbed() -> None:
    run = TaskRun("t1", f"use {KEY}", "k1", deadline=0.0, record_change=lambda k, c: None)
    run.answer = "x" * 380 + " " + KEY + " done"
    trace = build_trace(run)
    assert KEY not in trace.instruction and KEY[:12] not in trace.answer_preview
