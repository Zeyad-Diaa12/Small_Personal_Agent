"""A press in an app window, after text or a choice went into it, may have sent something
(ADR-0070): SPA does not ask the model to go on, and does not say nothing was sent."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.integrations import cua, local_apps, win32_ui
from spa_core.integrations.cua import driver as cua_driver
from spa_core.integrations.cua import predicates
from spa_core.tools.base import Tool, ToolFailed, ToolText, object_schema, tool
from spa_model import ModelResponse, ToolSpec

from .window_reads import printed

ASKED = "send the form for Alex Doe"
CLAIM = "The form was submitted."
NO_SIGN = (
    "SPA saw no sign that anything was sent, submitted, paid or ordered in this task, so check "
    "before relying on this answer or doing it again."
)
UNCONFIRMED = "SPA could not confirm that this was sent. Check before doing it again."
NAMES = ("get_window_state", "click", "set_value", "type_text", "press_key")
KEYS = ("pid", "window_id", "element_token", "label", "value", "text", "key", "keys",
        "modifiers", "delivery_mode", "include_screenshot", "tree_format", "session")  # fmt: skip
MAIN, OTHER = 2, 3
ACT, IDLE, OPEN, LOCKED = "Lodge", "Wait here", "Start a card", "Seal it"
BUTTONS = (ACT, IDLE, OPEN, LOCKED)


class App:
    """A made-up desktop app: a form with buttons in window 2, one more button in window 3."""

    def __init__(self) -> None:
        self.values = {"Subject": "", "Body": "", "Search": "", "Email address": ""}
        self.urgent, self.history, self.editor, self.done = False, False, False, 0
        self.cursor: str | None = None
        self.fails: dict[str, str] = {}  # a button -> what pressing it raises
        self.reads = 0
        self.snapshots: dict[str, int] = {}  # a press by token names no window

    def nodes(self, window: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "Window", "label": "Desk", "depth": 0}]

        def add(role: str, label: str, **more: Any) -> None:
            node = {"role": role, "label": label, "depth": 1, "enabled": True, "actions": []}
            out.append(node | more | {"element_index": len(out) - 1})

        if window == OTHER:
            add("Button", ACT, actions=["invoke"])
            return out
        add("TabItem", "History", selected=self.history, actions=["select"])
        fields = (("Edit", "Subject"), ("Document", "Body"), ("Edit", "Search"),
                  ("Edit", "Email address"))  # fmt: skip
        for role, name in fields:
            held = {"value": self.values[name]} if self.values[name] else {}
            add(role, name, actions=["set_value"], **held)
        add("CheckBox", "Urgent", selected=self.urgent, actions=["toggle"])
        for name in BUTTONS:
            add("Button", name, actions=["invoke"], enabled=name != LOCKED)
        if self.editor:
            add("Edit", "Recipient", actions=["set_value"])
        if self.done:
            add("Text", f"Lodged: {self.done}")
        return out

    def tool(self, name: str) -> Tool:
        schema = {"type": "object", "properties": {k: {} for k in KEYS}, "required": []}
        return Tool(ToolSpec(f"computer__{name}", "upstream", schema), "unknown",
                    lambda a: json.dumps(self.answer(name, dict(a))))  # fmt: skip

    def answer(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        window = args.get("window_id", MAIN)
        if name == "get_window_state":
            self.reads += 1
            data, text = printed(self.nodes(window))
            self.snapshots[f"s{self.reads}"] = window
            ids = {"snapshot_id": f"s{self.reads}", "pid": 1, "window_id": window}
            return {"text": text, "structured": data | ids}
        at = self.cursor
        if "element_token" in args:
            snapshot, index = args["element_token"].split(":")
            shown = self.nodes(self.snapshots[snapshot])
            at = next(n for n in shown if n.get("element_index") == int(index))["label"]
        key = str(args.get("key") or "")
        if name == "click" or (name == "press_key" and key == "space"):
            self.press(str(at))
        elif name == "set_value":
            self.values[str(at)] = args["value"]
        elif name == "type_text":
            self.cursor = at
            self.values[str(at)] += args["text"]
        elif key == "v" and "ctrl" in args.get("modifiers", []):
            self.values[str(at)] += "pasted words"
        return {"text": "Sent, effect not verified", "structured": {"landed_on_target": True}}

    def press(self, name: str) -> None:
        if name in self.fails:
            raise ToolFailed(self.fails[name])
        if name == ACT:
            self.done += 1
        elif name == OPEN:
            self.editor = True
        elif name == "Urgent":
            self.urgent = not self.urgent
        elif name == "History":
            self.history = True
        elif name in self.values:
            self.cursor = name


@pytest.fixture(autouse=True)
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_apps, "target_app", lambda t, outer, extra=None: "desk")
    monkeypatch.setattr(cua_driver, "app_name", lambda pid, fallback: "Desk")
    for name, value in (("has_class", False), ("waiting_over", None), ("web_frame", False)):
        monkeypatch.setattr(win32_ui, name, lambda *a, value=value: value)


def on(window: int = MAIN, **args: Any) -> dict[str, Any]:
    return {"pid": 1, "window_id": window} | args


READ = ("computer__get_window_state", on())
FILL = ("computer__fill", on(fields={"Subject": "Spare keys"}))
TYPE = ("computer__type_text", on(label="Subject", text="Spare keys"))
PASTE = ("computer__press_key", on(label="Subject", key="v", modifiers=["ctrl"]))
TICK = ("computer__click", on(label="Urgent"))


def press(name: str, window: int = MAIN) -> tuple[str, dict[str, Any]]:
    return "computer__click", on(window, label=name)


def key(name: str, **more: Any) -> tuple[str, dict[str, Any]]:
    return "computer__press_key", on(key=name, **more)


def run(
    harness, app: App, calls: list, *, mode: str = "auto", local: bool = False,
    reject: str = "",
):  # fmt: skip
    """A task that makes ``calls`` and then says the form is submitted. Returns the harness, the
    answer the user got and how often the model was asked."""
    driver = cua.CuaDriver(
        Path("cua-driver.exe"), run=lambda a: "", settle=0,
        local_apps=lambda: ["desk"] if local else [],
    )  # fmt: skip
    tools = [driver.adapt(app.tool(name)) for name in NAMES]
    replies: list[int] = []

    def script(messages, specs):
        replies.append(1)
        done = sum(m.role == "tool" for m in messages)
        if done < len(calls):
            return ModelResponse.of_call(*calls[done])
        return ModelResponse.of_text(CLAIM)

    h = harness(script, extra=tools)
    h.settings.approval_mode = mode
    h.agent.submit(ASKED)
    answered: set[str] = set()
    end = time.monotonic() + 30
    while time.monotonic() < end:
        for method, params in list(h.events):
            if method == "approval.requested" and params["approval_id"] not in answered:
                answered.add(params["approval_id"])
                choice = "reject" if params["tool"] == reject else "approve"
                h.agent.respond(params["approval_id"], choice)
            if method == "task.failed":
                raise AssertionError(params.get("error"))
            if method == "task.completed":
                return h, str(params["answer"]), len(replies)
        time.sleep(0.01)
    raise AssertionError(h.methods())


def claim_round(h: Any) -> bool:
    return any(e["kind"] == "claim_unbacked" for e in h.audit.tail())


def outcome(h: Any) -> tuple[bool, bool]:
    """Whether the last step committed, and whether it may have sent."""
    step = h.agent._last_run.steps[-1]
    return step.commit, step.may_have_sent


def sent_in_log(h: Any) -> list[str]:
    return [e["sent"] for e in h.audit.tail() if "sent" in e]


def failed(h: Any) -> list[str]:
    return [e["tool"] for e in h.audit.tail() if e["kind"] == "tool_result" and not e["ok"]]


def test_no_button_here_is_in_a_word_list() -> None:
    assert not any(predicates.finishes(name) for name in BUTTONS)


@pytest.mark.parametrize(
    ("args", "pasted"),
    [
        ({"keys": ["ctrl", "v"]}, True),
        ({"key": "ctrl+v"}, True),
        ({"key": "insert", "modifiers": ["shift"]}, True),
        ({"key": "v"}, False),
        ({"keys": ["ctrl", "c"]}, False),
    ],
)
def test_what_counts_as_a_paste(args: dict, pasted: bool) -> None:
    assert predicates.pastes(args) is pasted


@pytest.mark.parametrize(
    "entered",
    [[FILL], [READ, TYPE], [READ, PASTE], [READ, TICK]],
    ids=["fill", "type", "paste", "tick"],
)
def test_a_press_after_something_went_in_may_have_sent(harness, entered: list) -> None:
    """The button's label says nothing, so the only signs are that text or a choice went into
    this window and a button was pressed: going on could press it again."""
    app = App()
    calls = [*entered, press(ACT)]
    h, answer, replies = run(harness, app, calls)
    assert app.done == 1
    assert (answer, replies) == (f"{UNCONFIRMED}\n\n{CLAIM}", len(calls) + 1)
    assert outcome(h) == (False, True) and not claim_round(h)
    assert sent_in_log(h) == ["pressed"]


def test_a_press_that_changes_nothing_after_text_may_still_have_sent(harness) -> None:
    app = App()
    h, answer, _ = run(harness, app, [FILL, press(IDLE)])
    assert outcome(h) == (False, True) and not claim_round(h)
    assert answer.startswith(UNCONFIRMED) and NO_SIGN not in answer


def test_a_press_the_app_never_answered_may_have_sent(harness) -> None:
    app = App()
    app.fails[ACT] = "cua-driver call timed out"
    h, answer, _ = run(harness, app, [FILL, press(ACT)])
    assert outcome(h) == (False, True) and not claim_round(h)
    assert answer.startswith(UNCONFIRMED) and NO_SIGN not in answer


def test_text_from_a_fill_that_stopped_partway_counts(harness) -> None:
    fields = {"Subject": "Spare keys", "Colour": "red"}
    h, answer, _ = run(harness, App(), [("computer__fill", on(fields=fields)), press(ACT)])
    assert failed(h) == ["computer__fill"]
    assert outcome(h) == (False, True) and answer == f"{UNCONFIRMED}\n\n{CLAIM}"


def test_a_fill_that_put_nothing_in_does_not_count(harness) -> None:
    fill = ("computer__fill", on(fields={"Colour": "red"}))
    h, _, _ = run(harness, App(), [fill, press(ACT)])
    assert failed(h) == ["computer__fill"]
    assert outcome(h) == (False, False) and claim_round(h)


def test_a_press_with_nothing_put_in_leaves_the_claim_to_be_checked(harness) -> None:
    """A button that only opens a blank editor: the model is told once what SPA saw."""
    app = App()
    h, answer, replies = run(harness, app, [READ, press(OPEN)])
    assert app.editor
    assert outcome(h) == (False, False) and claim_round(h)
    assert (answer, replies) == (f"{NO_SIGN}\n\n{CLAIM}", 4)
    assert sent_in_log(h) == []  # an ordinary press is not shown as one that sent something


@pytest.mark.parametrize("name", ["History", "Urgent"], ids=["tab", "tick-box"])
def test_only_a_button_or_link_counts_as_a_press(harness, name: str) -> None:
    h, answer, _ = run(harness, App(), [FILL, press(name)])
    assert outcome(h) == (False, False) and claim_round(h)
    assert answer == f"{NO_SIGN}\n\n{CLAIM}"


def test_a_press_in_another_window_is_not_marked(harness) -> None:
    app = App()
    read_other = ("computer__get_window_state", on(OTHER))
    h, _, _ = run(harness, app, [FILL, read_other, press(ACT, OTHER)])
    assert app.done == 1
    assert outcome(h) == (False, False) and claim_round(h)


@pytest.mark.parametrize(
    "enter",
    [key("return"), key("enter"), key("return", modifiers=["ctrl"])],
    ids=["return", "enter", "ctrl-return"],
)
def test_enter_in_a_field_after_typing_may_have_sent(harness, enter: tuple) -> None:
    """A local app, where Enter is not taken for sending before it runs."""
    h, answer, _ = run(harness, App(), [READ, TYPE, enter], local=True)
    assert outcome(h) == (False, True) and not claim_round(h)
    assert answer == f"{UNCONFIRMED}\n\n{CLAIM}"


@pytest.mark.parametrize("label", ["Email address", "Search", "Body"])
@pytest.mark.parametrize("local", [False, True], ids=["other-app", "local-app"])
def test_enter_in_any_field_after_typing_may_have_sent(harness, label: str, local: bool) -> None:
    """A field's name can't show that Enter only looks something up: it may submit the form."""
    typed = ("computer__type_text", on(label=label, text="Spare keys"))
    # Twice: an Enter taken for sending is held back once while fields are still empty.
    h, answer, _ = run(harness, App(), [READ, typed, key("return"), key("return")], local=local)
    assert any(s.may_have_sent for s in h.agent._last_run.steps)
    assert not claim_round(h) and NO_SIGN not in answer


@pytest.mark.parametrize(
    ("label", "enter"),
    [("Subject", key("return", modifiers=["shift"])), ("Subject", key("tab"))],
    ids=["new-line", "other-key"],
)
def test_keys_that_cannot_send_are_not_marked(harness, label: str, enter: tuple) -> None:
    typed = ("computer__type_text", on(label=label, text="Spare keys"))
    h, _, _ = run(harness, App(), [READ, typed, enter], local=True)
    assert outcome(h) == (False, False) and claim_round(h)


def test_a_disabled_button_is_not_marked(harness) -> None:
    h, _, _ = run(harness, App(), [FILL, press(LOCKED)])
    assert failed(h) == ["computer__click"]
    assert outcome(h) == (False, False) and claim_round(h)


def test_a_refused_press_is_not_marked(harness) -> None:
    app = App()
    app.fails[ACT] = "Refused: nothing was pressed."
    h, _, _ = run(harness, app, [FILL, press(ACT)])
    assert failed(h) == ["computer__click"]
    assert outcome(h) == (False, False) and claim_round(h)
    assert sent_in_log(h) == []


def test_a_press_the_user_rejected_is_not_marked(harness) -> None:
    app = App()
    h, _, _ = run(harness, app, [FILL, press(ACT)], mode="manual", reject="computer__click")
    assert app.done == 0
    assert outcome(h) == (False, False) and sent_in_log(h) == []


@pytest.mark.parametrize(("mode", "click"), [("manual", "ask"), ("auto", "allow")])
def test_what_is_asked_first_does_not_change(harness, mode: str, click: str) -> None:
    """What a press did is noted after it ran, so it can't change whether it needed approval."""
    app = App()
    h, _, _ = run(harness, app, [FILL, press(ACT)], mode=mode)
    checks = [(e["tool"], e["decision"]) for e in h.audit.tail() if e["kind"] == "tool_check"]
    assert checks == [("computer__fill", click), ("computer__click", click)]
    cards = [p["tool"] for m, p in h.events if m == "approval.requested"]
    assert cards == (["computer__fill", "computer__click"] if mode == "manual" else [])


def test_a_press_with_no_known_window_is_not_marked(harness) -> None:
    """Steps that put nothing in record window 0, which must never match an unknown window."""
    press_it = tool(
        "press_it", "Press it.", object_schema(["n"]), risk="read_only",
        run=lambda args: ToolText("Pressed.", sent="pressed"),
    )  # fmt: skip
    replies = [ModelResponse.of_call("press_it", {"n": n}) for n in ("1", "2")]
    h = harness(lambda m, s: replies.pop(0) if replies else ModelResponse.of_text(CLAIM),
                extra=[press_it])  # fmt: skip
    h.agent.submit(ASKED)
    assert h.wait_for("task.completed")["answer"] == f"{NO_SIGN}\n\n{CLAIM}"
    assert outcome(h) == (False, False)
