"""What the agent loop does, recorded: every request to the model, audit row, event, tool run and
saved chat of a scripted task, in the order they happened (ADR-0075).

Each case is compared with the trace stored in ``traces/``. How to write them again is in
``traces/README.md``. Only ids, times and durations are normalised, so any other change in what
the loop does shows up as a difference.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import judge
from spa_core.agent.effort import EffortProfile
from spa_core.agent.skills import SkillBook
from spa_core.config import McpServerSettings
from spa_core.storage.skills import SkillStore, new_skill_text
from spa_core.tools.base import (
    EffectUnknown,
    NeedsUser,
    Tool,
    ToolFailed,
    ToolText,
    decision_image,
    tool,
)
from spa_core.tools.builtin import ask
from spa_core.tools.builtin.skills import skill_tools
from spa_model import (
    BackendError,
    Image,
    Message,
    ModelResponse,
    ScriptedBackend,
    ToolCall,
    Usage,
)

TRACES = Path(__file__).parent / "traces"
WRITE = "SPA_WRITE_TRACES"  # set to 1, the traces are written instead of compared
ANY = {"type": "object", "properties": {}}
MARKUP = "<tool_call><function=look></function></tool_call>"
SELECTED = "The quarterly garden figures"
SERVER = McpServerSettings(name="hub", url="https://hub.example/mcp")
# The loop is recorded, not the wording of the system prompt, which has tests of its own.
PROMPT = "You are SPA. Folders: {folders}.{skills}{about}"

Reply = ModelResponse | Exception | Callable[[], ModelResponse]


def say(text: str, *calls: ToolCall, **kw: Any) -> ModelResponse:
    return ModelResponse(text=text, tool_calls=calls, **kw)


def call(name: str, call_id: str | None = None, /, **arguments: Any) -> ToolCall:
    """A tool call; without ``call_id`` SPA gives it one itself."""
    return ToolCall(name, arguments, id=call_id)


def thought(
    text: str, tokens: int, *, cut: bool = False, calls: Sequence[ToolCall] = ()
) -> ModelResponse:
    return ModelResponse(
        text=text,
        tool_calls=tuple(calls),
        usage=Usage(reasoning_tokens=tokens),
        finish_reason="length" if cut else "stop",
    )


# ---- what is recorded --------------------------------------------------------------------------
def _plain(value: Any) -> Any:
    """``value`` as it is right now (the loop changes its lists later), with a longer text as
    its lines, so that a difference shows the line that changed."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(v) for v in value)
    if isinstance(value, str) and "\n" in value:
        return {"lines": value.split("\n")}
    return value if value is None or isinstance(value, (bool, int, float, str)) else repr(value)


def _picture(image: Image | None) -> str | None:
    return f"{image.mime} {hashlib.sha256(image.data).hexdigest()[:8]}" if image else None


def _message(m: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role, "text": m.content}
    if m.tool_call_id is not None:
        out["answers"] = m.tool_call_id
    if m.tool_calls:
        out["calls"] = [
            {"id": c.id, "tool": c.name, "arguments": c.arguments, "raw": c.raw_arguments}
            for c in m.tool_calls
        ]
    if m.images:
        out["images"] = [_picture(i) for i in m.images]
    return _plain(out)


class Model(ScriptedBackend):
    """Gives the scripted replies in order and records every request. One model lasts a whole
    case, over all of its tasks."""

    def __init__(self, rig: Rig, name: str, replies: Sequence[Reply], thinks: bool) -> None:
        super().__init__(self._answer, name, supports_thinking=thinks)
        self.rig, self.name, self.replies = rig, name, list(replies)

    def generate(self, messages: Any, tools: Any, config: Any) -> ModelResponse:
        now = [_message(m) for m in messages]
        before, self.rig.sent = self.rig.sent, now
        same = 0
        while same < min(len(now), len(before)) and now[same] == before[same]:
            same += 1
        self.rig.add(
            "model",
            self.name,
            same_as_last_request=same,  # so many messages at the start were sent before
            messages=now[same:],
            tools=[t.name for t in tools],
            settings=asdict(config),
        )
        return super().generate(messages, tools, config)

    def _answer(self, messages: Any, tools: Any) -> ModelResponse:
        if not self.replies:
            raise AssertionError("the case has no reply left for this request")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, ModelResponse) else reply()


class JudgingModel(Model):
    """A model that also answers SPA's own questions with chances, one list per question."""

    chances: list[list[float]]

    def choose(self, system: str, user: str, options: int) -> list[float]:
        self.rig.add("question", self.name, system=system, user=user, options=options)
        return self.chances.pop(0)


class Rig:
    """One case: an agent with scripted replies and made-up tools, and the record of its work."""

    def __init__(self, harness: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.monkeypatch, self.tmp_path = monkeypatch, tmp_path
        self.items: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []  # the last request
        self.models: list[Model] = []
        self.on: dict[str, Callable[[dict[str, Any]], object]] = {}  # done as an event is sent
        self._ids: list[str] = []
        self._state = ""
        monkeypatch.setattr("spa_core.agent.prompt.SYSTEM_PROMPT", PROMPT)
        real_id = uuid.uuid4

        def new_id() -> uuid.UUID:
            made = real_id()
            self._ids.append(made.hex)
            return made

        monkeypatch.setattr(uuid, "uuid4", new_id)
        self.h = harness([])
        self.settings, self.agent = self.h.settings, self.h.agent
        self.settings.allowed_folders = []
        self.offer()
        write = self.h.audit.write

        def audited(kind: str, **data: Any) -> dict[str, Any]:
            entry = write(kind, **data)
            self.add("audit", kind, **{k: v for k, v in entry.items() if k not in ("time", "kind")})
            return entry

        monkeypatch.setattr(self.h.audit, "write", audited)
        self.agent._emit = self._event
        self.agent._on_history = lambda history: self.add(
            "saved", "chat", messages=[_message(m) for m in history]
        )
        self.agent._on_task_finished = self._finished

    def add(self, what: str, name: str, **fields: Any) -> None:
        state = self.agent.state
        if state != self._state:  # the state the companion shows, when it changed
            self._state = state
            self.items.append({"state": state})
        self.items.append({what: name, **_plain(fields)})

    def _event(self, method: str, params: dict[str, Any]) -> None:
        self.add("event", method, **params)
        if act := self.on.get(method):
            act(params)

    def _finished(self, run: Any) -> None:
        self.add(
            "finished",
            run.id,
            steps_taken=run.info["steps"],
            completed=run.completed,
            cancelled=run.cancelled,
            asked=run.asked,
            doubted=run.doubted,
            answer=run.answer,
            tainted_at_end=run.tainted_at_end,
            recalled_lessons=run.recalled_lessons,
            discovery_request=run.discovery_request,
            steps=[asdict(s) for s in run.steps],
        )

    # ---- setting a case up ----
    def offer(self, *tools: Tool) -> None:
        """These tools and nothing else."""
        self.agent._tools = lambda: list(tools)

    def tool(
        self, name: str, work: str | Callable[[dict[str, Any]], str] = "ok", **kw: Any
    ) -> Tool:
        """A tool that records it ran. ``work`` is its result, or a function that gives one."""

        def run(args: dict[str, Any]) -> str:
            seen = _picture(decision_image.get())
            self.add("ran", name, arguments=args, seen_by_the_model=seen)
            return work if isinstance(work, str) else work(args)

        schema = kw.pop("schema", ANY)
        return tool(name, f"{name}.", schema, risk=kw.pop("risk", "read_only"), run=run, **kw)

    def replies(self, *replies: Reply, thinks: bool = False) -> Model:
        return self._use(Model(self, "scripted", replies, thinks))

    def judged(self, chances: list[list[float]], *replies: Reply) -> Model:
        self.monkeypatch.setitem(judge.DOUBT_BELOW, "scripted", 0.3)
        model = JudgingModel(self, "scripted", replies, False)
        model.chances = chances
        return self._use(model)

    def _use(self, model: Model) -> Model:
        self.models.append(model)
        self.agent._backend = lambda: model
        return model

    def run(self, text: str, attachments: Any = None, **kw: Any) -> None:
        """One task, until its thread is over: the last events come after its answer."""
        self.agent.submit(text, attachments, **kw)
        self.agent._thread.join(30)
        assert not self.agent._thread.is_alive(), "the task did not end"

    def expire(self, *_: Any) -> None:
        """The task's time is up from now on."""
        self.agent._active_run.deadline = time.monotonic()

    # ---- the record ----
    def record(self) -> str:
        left = [(m.name, len(m.replies)) for m in self.models if m.replies]
        assert not left, f"replies the loop never asked for: {left}"
        session = self.agent._session
        pending = session.pending_question
        self.items.append(
            {
                "end": "chat",
                "history": [_message(m) for m in session.history],
                "tainted": session.tainted,
                "private": session.private,
                "read_text": session.read_text,
                "skills_used": list(session.skills_used),
                "waits_for_an_answer_to": _plain(pending.request) if pending else None,
                "keeps_the_selection": pending is not None and pending.selection is not None,
            }
        )
        for item in self.items:
            for part in (item, *(item["steps"] if "finished" in item else ())):
                if "duration_ms" in part:
                    part["duration_ms"] = "<ms>"
        return self._name_ids(json.dumps(self.items, ensure_ascii=False, indent=1)) + "\n"

    def _name_ids(self, text: str) -> str:
        """Every random id by the order it first shows up in, so that what belongs together
        still does. SPA uses a whole id or its first 12 or 8 characters."""
        found = [(text.find(i[:8]), i) for i in self._ids]
        for n, (_, made) in enumerate(sorted(f for f in found if f[0] >= 0), 1):
            for size in (32, 12, 8):
                text = text.replace(made[:size], f"<id {n}>")
        return text


# ---- the cases ---------------------------------------------------------------------------------
CASES: dict[str, Callable[[Rig], None]] = {}


def case(run: Callable[[Rig], None]) -> Callable[[Rig], None]:
    CASES[run.__name__] = run
    return run


@case
def plain_answer(rig: Rig) -> None:
    rig.replies(say("Hello Alex."))
    rig.run("hello")


@case
def tool_then_answer(rig: Rig) -> None:
    rig.offer(rig.tool("look", "Two rows."))
    rig.replies(say("Let me look.", call("look", "c1", at="table")), say("There are two rows."))
    rig.run("how many rows are there")


@case
def stop_while_a_tool_runs(rig: Rig) -> None:
    rig.offer(rig.tool("look", lambda a: rig.agent.cancel() or "Two rows."), rig.tool("other"))
    rig.replies(say("", call("look"), call("other")))
    rig.run("how many rows are there")


@case
def stop_during_a_reply(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(lambda: rig.agent.cancel() or say("Let me look.", call("look")))
    rig.run("how many rows are there")


@case
def stop_at_an_approval(rig: Rig) -> None:
    rig.offer(rig.tool("change", risk="sensitive"))
    rig.on["approval.requested"] = lambda p: rig.agent.cancel()
    rig.replies(say("", call("change", row=1)))
    rig.run("change the first row")


@case
def approval_given(rig: Rig) -> None:
    rig.offer(rig.tool("change", "Changed.", risk="sensitive"))
    rig.on["approval.requested"] = lambda p: rig.agent.respond(p["approval_id"], "approve")
    rig.replies(say("", call("change", row=1)), say("The first row is changed."))
    rig.run("change the first row")


@case
def approval_refused(rig: Rig) -> None:
    rig.offer(rig.tool("change", risk="sensitive"), rig.tool("look"))
    rig.on["approval.requested"] = lambda p: rig.agent.respond(p["approval_id"], "reject")
    rig.replies(
        say("", call("change", row=1), call("look")),
        say("", call("change", row=2)),
        say("I did not change it."),
    )
    rig.run("change the first row")


def _fails(message: str = "Error: the table is locked.") -> Callable[[Any], str]:
    def work(args: dict[str, Any]) -> str:
        raise ToolFailed(message.format(**args))

    return work


@case
def batch_where_the_second_call_fails(rig: Rig) -> None:
    rig.offer(rig.tool("look", "Two rows."), rig.tool("read_lock", _fails()))
    rig.replies(
        say("Checking.", call("look", "c1"), call("read_lock", "c2"), call("look", "c3", at="end")),
        say("The table is locked."),
    )
    rig.run("check the table")


def _server_tool(rig: Rig, name: str, work: Any, **kw: Any) -> Tool:
    made = rig.tool(
        f"hub__{name}", work, risk="unknown", source=SERVER.name, remote_name=name,
        server_identity=SERVER.identity(), untrusted=True, data_egress="remote", **kw,
    )  # fmt: skip
    rig.settings.mcp_servers = [SERVER]
    rig.settings.always_allow.append(made.permission_key)
    return made


@case
def uncertain_result_in_a_batch(rig: Rig) -> None:
    def lost(args: dict[str, Any]) -> str:
        raise EffectUnknown("Error: the connection was lost.")

    rig.offer(_server_tool(rig, "update_row", lost), rig.tool("look"))
    rig.replies(
        say("", call("hub__update_row", row=1), call("look")), say("The first row is updated.")
    )
    rig.run("change the first row")


@case
def step_limit_with_a_last_answer(rig: Rig) -> None:
    rig.settings.max_steps = 2
    rig.offer(rig.tool("look", lambda a: f"Page {a['page']}."))
    rig.replies(
        say("", call("look", page=1)), say("", call("look", page=2)), say("I read two pages.")
    )
    rig.run("look through all the pages")


@case
def step_limit_with_no_last_answer(rig: Rig) -> None:
    rig.settings.max_steps = 1
    rig.offer(rig.tool("look"))
    rig.replies(say("", call("look")), say(" "))
    rig.run("look through all the pages")


@case
def call_limit_inside_a_batch(rig: Rig) -> None:
    rig.settings.max_steps = 2
    rig.offer(rig.tool("look", lambda a: f"Page {a['page']}."))
    rig.replies(
        say("", *(call("look", page=n) for n in range(1, 5))), say("I read two pages of four.")
    )
    rig.run("look through all the pages")


@case
def the_same_failure_three_times(rig: Rig) -> None:
    rig.offer(rig.tool("read_lock", _fails()), rig.tool("look"))
    again = say("", call("read_lock"), call("look"))
    rig.replies(again, say("", call("read_lock", n=2)), again, say("The table stays locked."))
    rig.run("check the table")


@case
def eight_failures_in_a_row(rig: Rig) -> None:
    rig.offer(rig.tool("read_row", _fails("Error: there is no row {n}.")))
    rig.replies(*(say("", call("read_row", n=n)) for n in range(8)), say("No row could be read."))
    rig.run("read the rows")


@case
def the_same_words_every_step(rig: Rig) -> None:
    rig.offer(rig.tool("look", lambda a: f"Page {a['page']}."))
    rig.replies(
        *(say("On.", call("look", page=n), call("look", page=n + 0.5)) for n in range(8)),
        say("I read seven pages."),
    )
    rig.run("look through all the pages")


@case
def actions_that_change_nothing(rig: Rig) -> None:
    rig.offer(rig.tool("press", "Nothing changed.", risk="reversible"))
    rig.replies(*(say("", call("press", n=n)) for n in range(6)), say("Pressing does nothing."))
    rig.run("press until it opens")


@case
def newer_read_replaces_the_older(rig: Rig) -> None:
    rig.offer(rig.tool("look", lambda a: f"Row {a['row']}.", supersedes=lambda a: "table"))
    rig.replies(
        say("", call("look", row=1)), say("", call("look", row=2)), say("I read both rows.")
    )
    rig.run("read the rows")


@case
def big_texts_are_read_in_pieces(rig: Rig) -> None:
    rig.settings.model.context, rig.settings.model.max_tokens = 4096, 1024
    rig.offer(rig.tool("look", "row " * 1500))
    rig.replies(
        say("", call("look")),
        say("", call("read_more", ref=2, start=1787)),
        say("The rows are all alike."),
    )
    rig.run("compare the table with this: " + "cell " * 1200)


@case
def empty_reply_once(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say("", call("look")), say(""), say("All good."))
    rig.run("check the table")


@case
def empty_reply_twice(rig: Rig) -> None:
    rig.replies(say(""), say(" "))
    rig.run("check the table")


@case
def calls_written_as_text_once(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say(MARKUP), say("", call("look")), say("All good."))
    rig.run("check the table")


@case
def calls_written_as_text_twice(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say(MARKUP), say(MARKUP), say(f"I could not look. {MARKUP}"))
    rig.run("check the table")


@case
def malformed_calls(rig: Rig) -> None:
    """A call to no tool, one whose arguments could not be read, then one written as text: the
    three share one count."""
    rig.agent._effort_profile = lambda: _profile()
    rig.offer(rig.tool("look"))
    rig.replies(
        say("", call("lok")),
        say("", ToolCall("look", None, "{at: table")),
        say(MARKUP),
        say("I could not look."),
        thinks=True,
    )
    rig.run("check the table")


@case
def outcome_check_retries_then_is_unsure(rig: Rig) -> None:
    rig.settings.routing = True
    rig.offer(rig.tool("look", "One row."))
    rig.judged(
        [[0.1, 0.2, 0.1, 0.6], [0.1, 0.9], [0.4, 0.6], [0.9, 0.1]],
        say("", call("look")),
        say("There are two rows."),
        say("", call("look", at="end")),
        say("There are two rows, I looked again."),
    )
    rig.run("how many rows are there")


@case
def outcome_check_is_unsure_when_a_retry_is_unsafe(rig: Rig) -> None:
    rig.offer(rig.tool("press", "Pressed.", risk="reversible"))
    rig.judged([[0.1, 0.9]], say("", call("press")), say("It is open."))
    rig.run("press the button")


@case
def outcome_check_agrees(rig: Rig) -> None:
    rig.offer(rig.tool("look", "Two rows."))
    rig.judged([[0.9, 0.1]], say("", call("look")), say("There are two rows."))
    rig.run("how many rows are there")


@case
def asks_the_user(rig: Rig) -> None:
    rig.offer(rig.tool("look", "Two drafts."), *ask.ask_tools())
    question = {"question": "Which draft should I send?", "choices": ["spring", "autumn"]}
    rig.replies(
        say(
            "I will ask.",
            call("look", "c1"),
            call("ask_user", "c2", **question),
            call("look", "c3", at="end"),
        ),
        say("I have no way to send the spring draft."),
    )
    rig.run("Send an email to alex@example.org with the spring or autumn draft")
    rig.run("use spring")


@case
def says_it_should_ask(rig: Rig) -> None:
    rig.offer(rig.tool("look", lambda a: f"Page {a['page']}."), *ask.ask_tools())
    words = "I should ask the user."
    rig.replies(
        say(words, call("look", page=1), call("look", page=2)),
        say(words, call("look", page=3)),
        say("All read."),
    )
    rig.run("look through all the pages")


@case
def question_back_and_its_answer(rig: Rig) -> None:
    rig.replies(say("What subject should it have?"), say("I have no way to send it."))
    rig.run("Send an email to alex@example.org")
    rig.run("Garden news")


@case
def question_back_about_a_selection(rig: Rig) -> None:
    rig.replies(say("Which address should it come from?"), say("I have no way to send it."))
    picked = {"kind": "selection", "text": SELECTED, "app": "Reader"}
    rig.run("Send this text in an email to alex@example.org", [picked])
    rig.run("from the work one")


@case
def asks_the_user_about_a_selection(rig: Rig) -> None:
    rig.offer(*ask.ask_tools())
    rig.replies(
        say("", call("ask_user", question="Which address should it come from?")),
        say("I have no way to send it."),
    )
    picked = {"kind": "selection", "text": SELECTED, "app": "Reader"}
    rig.run("Send this text in an email to alex@example.org", [picked])
    rig.run("from the work one")


@case
def saved_facts_and_lessons(rig: Rig) -> None:
    memory = rig.h.memory
    fact = {"id": 3, "text": "Alex Doe keeps notes in Paper Mill."}
    lesson = {"id": 7, "tool": "look", "lesson": "Look at the end first."}
    rig.monkeypatch.setattr(memory, "for_task", lambda text: [fact])
    rig.monkeypatch.setattr(memory.episodes, "recall_lessons", lambda text: [lesson])
    rig.offer(*ask.ask_tools())
    question = {"question": "Where should it go?", "choices": ["Paper Mill", "Green Ink"]}
    rig.replies(say("", call("ask_user", **question)))
    rig.run("save this thought")


@case
def slash_skill(rig: Rig) -> None:
    store = SkillStore(rig.tmp_path / "skills")
    store.save(new_skill_text("notes", "Write notes.", "Use three bullets."))
    store.save(new_skill_text("checks", "Check notes.", "Look for names."))
    names = ["notes", "checks"]
    rig.agent._skills = SkillBook(store, lambda: names)
    rig.offer(*(t for t in skill_tools(store, lambda: names) if t.name == "use_skill"))
    rig.replies(say("", call("use_skill", name="checks")), say("Here are the notes."))
    rig.run("/notes for the meeting")


def _picture_tool(rig: Rig, sees: bool) -> Tool:
    shots = iter(range(9))

    def take(args: dict[str, Any]) -> str:
        n = next(shots)
        return ToolText(f"Picture {n}.", (Image("image/png", b"picture %d" % n),))

    projector = rig.tmp_path / "projector.gguf"
    projector.write_bytes(b"x")
    model = rig.settings.model
    model.vision, model.projectors = {model.alias: sees}, {model.alias: str(projector)}
    rig.settings.computer_use = True
    return rig.tool("computer__zoom", take, side_effects=("computer",))


def _screenshot(rig: Rig, sees: bool) -> None:
    rig.agent._effort_profile = lambda: _profile()
    rig.offer(_picture_tool(rig, sees), rig.tool("look"), rig.tool("computer__read", _fails()))
    rig.replies(
        say("Taking a picture.", call("computer__zoom"), call("look")),
        say("", call("look"), call("computer__zoom", at="corner")),
        say("Reading it now.", call("computer__read"), call("computer__zoom")),
        say("It shows a table."),
        thinks=True,
    )
    rig.run("what is on the screen")


@case
def screenshot_in_a_batch_with_vision(rig: Rig) -> None:
    _screenshot(rig, True)


@case
def screenshot_in_a_batch_without_vision(rig: Rig) -> None:
    _screenshot(rig, False)


@case
def vision_turned_off_after_a_screenshot(rig: Rig) -> None:
    def turn_off(params: dict[str, Any]) -> None:
        if params["step"] == 2:
            rig.settings.model.vision = {rig.settings.model.alias: False}

    rig.offer(_picture_tool(rig, True), rig.tool("look"))
    rig.on["agent.thinking"] = turn_off
    rig.replies(say("", call("computer__zoom")), say("", call("look")), say("I can't see it."))
    rig.run("what is on the screen")


@case
def reply_cut_off(rig: Rig) -> None:
    rig.replies(
        say("One, two,", finish_reason="length"),
        say("One, two, three.", finish_reason="stop"),
        say("Four,", finish_reason="length"),
        say("Four, five,", finish_reason="length"),
    )
    rig.run("count to three")
    rig.run("go on")


@case
def call_cut_off(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    cut = say("", call("look"), finish_reason="length")
    rig.replies(cut, cut)
    rig.run("check the table")


@case
def reply_cut_off_while_thinking(rig: Rig) -> None:
    rig.settings.effort_mode = "always"
    rig.offer(rig.tool("look"))
    rig.replies(
        thought("", 40, calls=[call("look"), call("look", at="end")]),
        thought("", 60, cut=True),
        thought("One, two,", 0, cut=True),
        thought("One, two, three,", 0, cut=True),
        thought("", 20),
        thought("Four.", 0),
        thinks=True,
    )
    rig.run("count to three")
    rig.run("go on")


@case
def task_started_by_a_watch(rig: Rig) -> None:
    rig.offer(rig.tool("look", "Three new rows."), *ask.ask_tools())
    rig.replies(say("", call("look")), say("There are three new rows."))
    rig.run("Send an email to alex@example.org when there are new rows", initiator="watch")


@case
def time_limit_before_the_first_request(rig: Rig) -> None:
    rig.on["instruction.received"] = rig.expire
    rig.replies(say("I had no time to look."))
    rig.run("check the table")


@case
def time_limit_before_a_later_request(rig: Rig) -> None:
    rig.offer(rig.tool("look", lambda a: rig.expire() or "Two rows."))
    rig.replies(say("", call("look")), say("There are two rows."))
    rig.run("check the table")


@case
def time_limit_right_before_a_tool(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.on["tool.started"] = rig.expire
    rig.replies(say("", call("look")), say("I had no time to look."))
    rig.run("check the table")


@case
def time_limit_at_the_step_limit(rig: Rig) -> None:
    rig.settings.max_steps = 1
    rig.offer(rig.tool("look", lambda a: rig.expire() or "Two rows."))
    rig.replies(say("", call("look")), say("There are two rows."))
    rig.run("check the table")


@case
def a_step_for_the_user_and_continue(rig: Rig) -> None:
    def sign_in(args: dict[str, Any]) -> str:
        raise NeedsUser("Type the code yourself.", on_continue=lambda: rig.add("ran", "continued"))

    rig.offer(rig.tool("sign_in", sign_in), rig.tool("look"))
    rig.on["task.waiting"] = lambda p: rig.agent.continue_task()
    rig.replies(say("", call("sign_in"), call("look")), say("", call("look")), say("Signed in."))
    rig.run("sign in")


@case
def finish_hook_for_a_claim(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say("", call("look")), say("I sent the note."), say("I sent the note, really."))
    rig.run("send the note to the team")


@case
def finish_hook_for_an_unseen_change(rig: Rig) -> None:
    click = rig.tool("computer__click", "Nothing changed.", risk="reversible")
    rig.offer(click, rig.tool("computer__get_window_state", "The box is ticked."))
    rig.replies(
        say("", call("computer__click", label="Box")),
        say("The box is ticked."),
        say("", call("computer__get_window_state")),
        say("The box is ticked."),
    )
    rig.run("tick the box")


@case
def says_it_cannot(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say("I can't look at tables."), say("", call("look")), say("All good."))
    rig.run("check the table")


@case
def corrected_question(rig: Rig) -> None:
    rig.offer(rig.tool("look"), *ask.ask_tools())
    rig.replies(
        say("", call("ask_user", question="What subject should I use?")),
        say("What subject should it have?"),
        say("What title should it have?"),
        say("I have no way to send it."),
    )
    rig.run("Send an email to alex@example.org, you choose the subject")
    rig.run("Send an email to sam@example.org, you choose the title")


@case
def blocked_calls(rig: Rig) -> None:
    queries = {"queries": {"type": "array", "items": {"type": "object"}}}
    search = {"type": "object", "properties": queries, "required": ["queries"]}
    found = json.dumps({"data": {"results": [{"primary_tool_slugs": ["SEND_MAIL"]}]}})
    done = ToolText('{"ok": true}', confirmed=True)
    rig.offer(
        _server_tool(rig, "search_tools", ToolText(found, confirmed=True), schema=search),
        _server_tool(rig, "manage_connections", done),
        _server_tool(rig, "send_email", done),
        rig.tool("launch_app"),
    )
    send = call("hub__send_email", to="alex@example.org", body="Garden news.")
    rig.replies(
        say("", call("hub__search_tools", queries=[{"use_case": "mail"}]), call("launch_app")),
        say("", call("hub__manage_connections", action="add")),
        say("", call("launch_app", name="Mail")),
        say("", send),
        say("", send),
        say("The email is sent."),
    )
    rig.run("Send an email to alex@example.org about the garden")


def _profile(step_up: str | None = None, in_all: int = 0) -> EffortProfile:
    return EffortProfile({"tools": True, "screen": True}, 512, step_up, in_all)


@case
def what_raises_the_effort(rig: Rig) -> None:
    """The first reason of a step counts; working steps lower it again."""
    rig.agent._effort_profile = lambda: _profile(in_all=300)

    def lost(args: dict[str, Any]) -> str:
        raise EffectUnknown("Error: the connection was lost.")

    page = rig.tool("read_page", lambda a: f"Page {a['n']}.", untrusted=True)
    rig.offer(page, _server_tool(rig, "update_row", lost), rig.tool("read_lock", _fails()))
    rig.replies(
        say("", call("read_page", n=1)),
        thought("", 30, calls=[call("read_page", n=2)]),
        say("", call("hub__update_row", row=1)),
        thought("", 280, calls=[call("read_lock")]),
        say("I could not finish."),
        thinks=True,
    )
    rig.run("update the rows")


@case
def two_reasons_in_one_step(rig: Rig) -> None:
    rig.agent._effort_profile = lambda: _profile()
    rig.offer(rig.tool("read_page", _fails("Error: no page {n}."), untrusted=True))
    rig.replies(say("", call("read_page", n=1)), say("There is no page."), thinks=True)
    rig.run("read the page")


@case
def no_room_left_to_think(rig: Rig) -> None:
    rig.settings.effort_mode = "always"
    rig.settings.model.context, rig.settings.model.max_tokens = 4096, 2048
    rig.replies(say("They are all alike."), thinks=True)
    turns = [Message("user", "word " * 930), Message("assistant", "Noted.")]
    rig.agent.load_history(turns, tainted=False, private=False, read_text=False)
    rig.run("compare the words")


@case
def outcome_check_raises_the_effort(rig: Rig) -> None:
    rig.agent._effort_profile = lambda: _profile()
    rig.offer(rig.tool("look", "One row."))
    model = rig.judged(
        [[0.1, 0.9], [0.9, 0.1]],
        say("", call("look")),
        say("There are two rows."),
        say("There is one row."),
    )
    model.supports_thinking = True
    rig.run("how many rows are there")


def _steps_up(rig: Rig, thinks: bool) -> None:
    """Failures raise the effort, then the model; the bigger one also gives the last answer."""
    rig.settings.max_steps = 5
    bigger = Model(
        rig,
        "bigger",
        [
            thought("", 30, calls=[call("read_row", n=3)]),
            say("", call("look")),
            say("", call("look", at="end")),
            say("Partly."),
        ],
        thinks,
    )
    rig.models.append(bigger)
    rig.agent._effort_profile = lambda: _profile("bigger")
    rig.agent._step_up = lambda alias: rig.add("ran", "step up", to=alias) or bigger
    rig.offer(rig.tool("read_row", _fails("Error: there is no row {n}.")), rig.tool("look"))
    rig.replies(
        say("", call("read_row", n=1)),
        thought("", 50, calls=[call("read_row", n=2)]),
        thinks=thinks,
    )
    rig.run("read the rows")


@case
def steps_up_to_a_bigger_model(rig: Rig) -> None:
    _steps_up(rig, True)


@case
def steps_up_without_thinking(rig: Rig) -> None:
    _steps_up(rig, False)


@case
def long_chat_is_summarized_and_recalled(rig: Rig) -> None:
    turns = [m for i in range(40) for m in (Message("user", f"question {i} " + "word " * 60),
                                            Message("assistant", f"answer {i}"))]  # fmt: skip
    rig.settings.model.context, rig.settings.model.max_tokens = 8192, 1024
    rig.settings.model.compact_at = 2048
    row = {"speaker": "user", "text": "The garden gate code is 4417.", "time": 0}
    rig.agent._recall_search = lambda query, limit: [row]
    rig.offer(rig.tool("look"))
    rig.agent.load_history(turns, tainted=False, private=False, read_text=False)
    rig.replies(say("- They asked about words."), say("", call("look")), say("It is 4417."))
    rig.run("what is the garden gate code")


@case
def no_model(rig: Rig) -> None:
    rig.agent._backend = lambda: None
    rig.run("check the table")


@case
def model_error_after_a_step(rig: Rig) -> None:
    rig.offer(rig.tool("look"))
    rig.replies(say("", call("look")), BackendError("the server closed the connection"))
    rig.run("check the table")


# ---- the tests ---------------------------------------------------------------------------------
def _record(name: str, harness: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    rig = Rig(harness, tmp_path, monkeypatch)
    CASES[name](rig)
    return rig.record()


@pytest.mark.parametrize("name", CASES)
def test_the_loop_does_what_its_trace_says(
    name: str, harness: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _record(name, harness, tmp_path, monkeypatch)
    stored = TRACES / f"{name}.json"
    if os.environ.get(WRITE) == "1":
        stored.write_text(record, encoding="utf-8", newline="\n")
    assert stored.is_file(), f"no stored trace for {name}: see {TRACES.name}/README.md"
    assert record.splitlines() == stored.read_text(encoding="utf-8").splitlines()


def test_every_stored_trace_has_its_case() -> None:
    assert {p.stem for p in TRACES.glob("*.json")} == set(CASES)


@pytest.mark.parametrize(
    "name", ["question_back_about_a_selection", "asks_the_user_about_a_selection"]
)
def test_a_selection_reaches_the_model_and_nothing_that_is_kept(
    name: str, harness: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also after a question back, when the next message brings the selection to the model again
    (ADR-0059)."""
    items = json.loads(_record(name, harness, tmp_path, monkeypatch))
    asked = [i for i in items if "model" in i]
    assert len(asked) == 2 and all(SELECTED in json.dumps(i) for i in asked)
    assert not [i for i in items if "model" not in i and SELECTED in json.dumps(i)]
    assert SELECTED not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
