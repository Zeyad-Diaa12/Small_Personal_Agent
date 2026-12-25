"""An answer that offers or describes the work, or tells how things are without having looked, is
sent back once (ADR-0070, 2026-12-25)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from spa_core.agent import judge
from spa_core.shared.intents import offers_to_act
from spa_core.tools.base import ToolText, object_schema, tool
from spa_model import ModelResponse, ScriptedBackend

LEFT, DONE, WANTED = "left", "done", "wanted"
QUESTIONS = {
    judge._LEFT_QUESTION: LEFT,
    judge._DONE_QUESTION: DONE,
    judge._WANTED_QUESTION: WANTED,
}


class Asked(ScriptedBackend):
    """A scripted model that says the same chance each time it is asked one of the questions:
    that work was left, that it is done, that a step is wanted."""

    def __init__(self, script: list[ModelResponse], **chances: float) -> None:
        super().__init__(script)
        self.chances = {LEFT: 0.0, DONE: 1.0, WANTED: 0.0, **chances}
        self.asked: list[str] = []

    def choose(self, system: str, user: str, options: int) -> list[float]:
        name = QUESTIONS[json.loads(user)["criterion"]]
        self.asked.append(name)
        chance, rest = self.chances[name], (1 - self.chances[name]) / (options - 1)
        spread = [rest] * options
        spread[1 if name == LEFT else 0] = chance  # where each question lists that option
        return spread


@pytest.fixture(autouse=True)
def _measured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(judge.STOPS_SHORT, "scripted", (0.45, 0.50))
    monkeypatch.setitem(judge.WANTS_STEP, "scripted", 0.70)


def say(text: str) -> ModelResponse:
    return ModelResponse.of_text(text)


def look() -> ModelResponse:
    return ModelResponse.of_call("computer__get_window_state", {})


def press() -> ModelResponse:
    return ModelResponse.of_call("computer__click", {})


OFFER = "The timer is set to five minutes. Would you like me to press Start?"
ASK = "start the timer"


class Rig:
    def __init__(self, harness: Any, *script: ModelResponse, **chances: float) -> None:
        self.model = Asked(list(script), **chances)
        self.pressed = 0
        self.sent = ""  # what a press may have sent, as the adapter saw it
        window = tool(
            "computer__get_window_state", "Look.", object_schema([]), risk="read_only",
            run=lambda a: "Timer. Start.",
        )  # fmt: skip
        click = tool(
            "computer__click", "Click.", object_schema([]), risk="read_only", run=self._press,
        )  # fmt: skip
        self.h = harness([], extra=[window, click])
        self.h.agent._backend = lambda: self.model

    def _press(self, args: dict[str, Any]) -> ToolText:
        self.pressed += 1
        return ToolText("Pressed.", sent=self.sent)

    def ask(self, text: str) -> dict[str, Any]:
        self.h.events.clear()
        self.h.agent.submit(text)
        self.h.agent._thread.join(20)
        return self.h.wait_for("task.completed", timeout=15)

    def sent_back(self) -> int:
        rows = self.h.audit.path.read_text(encoding="utf-8").splitlines()
        return sum(json.loads(r)["kind"] == "stopped_short" for r in rows)


def test_an_offer_to_do_what_was_asked_is_sent_back_and_done(harness) -> None:
    rig = Rig(harness, look(), say(OFFER), press(), say("Started."), left=0.8, done=0.2)
    assert rig.ask(ASK)["answer"].startswith("Started.")
    assert rig.pressed == 1 and rig.sent_back() == 1
    # The note is SPA's and the offer never reached the user: the chat keeps neither.
    kept = [m.content for m in rig.h.agent._session.history]
    assert not any(judge.RETRY_START in text or text == OFFER for text in kept)


def test_it_is_sent_back_only_once(harness) -> None:
    rig = Rig(harness, look(), say(OFFER), say(OFFER), left=0.8, done=0.2)
    assert rig.ask(ASK)["answer"].startswith(OFFER) and rig.sent_back() == 1


@pytest.mark.parametrize(("left", "done"), [(0.3, 0.2), (0.8, 0.7)])
def test_both_questions_must_agree(harness, left: float, done: float) -> None:
    rig = Rig(harness, look(), say(OFFER), left=left, done=done)
    assert rig.ask(ASK)["answer"].startswith(OFFER) and rig.sent_back() == 0


@pytest.mark.parametrize(
    "answer",
    [
        "Which timer do you mean, the short or the long one?",
        "The list is open. Would you like me to delete the old timer?",
        "It is written. Shall I send it?",
    ],
)
def test_what_only_the_user_can_say_reaches_the_user(harness, answer: str) -> None:
    rig = Rig(harness, look(), say(answer), left=0.9, done=0.1)
    assert rig.ask(ASK)["answer"] == answer and rig.model.asked == []


def test_nothing_is_sent_back_after_a_step_that_may_not_happen_twice(harness) -> None:
    rig = Rig(harness, press(), say("It is filled in."), left=0.9, done=0.2)
    rig.sent = "requested"
    rig.ask("fill in the form")
    assert LEFT not in rig.model.asked and rig.sent_back() == 0


def test_a_user_who_wants_to_look_first_is_waited_for(harness) -> None:
    rig = Rig(harness, look(), say(OFFER), left=0.9, done=0.1)
    rig.ask("set the timer to five minutes and wait for my confirmation")
    assert LEFT not in rig.model.asked and rig.sent_back() == 0


def test_the_setting_that_turns_checks_off_turns_this_off(harness) -> None:
    rig = Rig(harness, look(), say(OFFER), left=0.9, done=0.1)
    rig.h.settings.outcome_check = False
    assert rig.ask(ASK)["answer"] == OFFER and rig.model.asked == []


def test_a_model_nobody_measured_is_not_asked(harness, monkeypatch) -> None:
    monkeypatch.delitem(judge.STOPS_SHORT, "scripted")
    monkeypatch.delitem(judge.WANTS_STEP, "scripted")
    rig = Rig(harness, look(), say(OFFER), left=0.9, done=0.1)
    assert rig.ask(ASK)["answer"] == OFFER and rig.model.asked == []


# ---- a task without a step ----------------------------------------------------------------------
def test_an_answer_about_a_window_nobody_looked_at_is_sent_back(harness) -> None:
    rig = Rig(harness, look(), say("Ready."), say("Running, 4:59."), look(), say("Not started."))
    rig.ask("open the timer")
    rig.model.chances[WANTED] = 0.9
    assert rig.ask("start it yourself")["answer"].startswith("Not started.")
    assert rig.sent_back() == 1


def test_thanks_after_work_is_just_answered(harness) -> None:
    rig = Rig(harness, look(), say("Ready."), say("You are welcome."), wanted=0.1)
    rig.ask("open the timer")
    assert rig.ask("thanks")["answer"] == "You are welcome."
    assert rig.model.asked[-1] == WANTED and rig.sent_back() == 0


def test_a_chat_without_work_in_a_window_is_not_asked(harness) -> None:
    rig = Rig(harness, say("Paris."), wanted=0.9)
    assert rig.ask("what is the capital of France?")["answer"] == "Paris."
    assert rig.model.asked == []


# ---- what counts as an offer --------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "It is open. Would you like me to press Start?",
        "Do you want me to go on?",
        "Shall I turn it on now, or would you rather do it yourself?",
        "The page is open. Should I fill in the first field? Anything else?",
        "النافذة مفتوحة. هل تريد أن أضغط على ابدأ؟",
        "عايزني اكمل؟",
    ],
)
def test_an_offer_asks_for_nothing_the_user_has_to_say(text: str) -> None:
    assert offers_to_act(text)


@pytest.mark.parametrize(
    "text",
    [
        "It is open.",
        "Anything else?",
        "Which one should I open?",
        "Should I use the red or the blue one?",
        "Would you like me to delete it?",
        "Do you want me to send it now?",
        "Shall I pay with the saved card?",
        "Should I close the window without saving?",
        "Do you want me to accept the terms?",
        "Shall I confirm it?",
        "هل تريد أن أوافق على الشروط؟",
        "Would you like me to press Start? Which level do you want?",
        "هل تريد أن أحذف الملف؟",
        "هل تريد أن أرسل الرسالة؟",
        "أي ملف تقصد؟",
    ],
)
def test_a_real_question_is_not_an_offer(text: str) -> None:
    assert not offers_to_act(text)
