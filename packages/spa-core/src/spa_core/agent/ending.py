"""The one way a task ends (ADR-0075).

``close_task`` runs for every way out: an answer, a question, a limit, Stop, a model that failed or
an error in SPA. It saves the user's message, the results so far, a closing note written by code,
and the answer if there is one, so that the next message starts from what really happened.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from spa_model import BackendError, Message, ToolCall

from spa_core.agent import judge
from spa_core.agent.context_pipeline import ContextPipeline
from spa_core.agent.state import Action, Cancelled, OutOfSteps
from spa_core.agent.state import OutOfTime as OutOfTime
from spa_core.agent.turn import TurnState
from spa_core.storage.redact import scrub
from spa_core.tools.base import SignInEnded
from spa_core.tools.builtin import ask

EndKind = Literal["done", "asked", "steps", "time", "model", "stopped", "auth_expired", "error"]

# SPA's own notes to the model inside a task. They and the replies they answered are not kept.
# A first answer that says "I can't" without trying a tool gets this once a task: the 2B
# model said it could not open websites while it had a browser (v0.2.0 run, 2026-12-07).
CANNOT_NUDGE = (
    "(SPA: you said you cannot do this, without trying a tool. Look at your tools: if one of "
    "them can do what the user asked, call it now. If none can, give your answer again.)"
)
EMPTY_NUDGE = (
    "Your last reply was empty. Go on with the next step, or give the final answer if the task "
    "is done."
)
MARKUP_NUDGE = (
    "(SPA: your tool call was written as text and did not run. Call the tool, or answer in "
    "plain sentences.)"
)

ANSWERED = frozenset({"done", "asked", "steps", "time"})  # the ends that have an answer
NOT_RUN = "Not run: SPA stopped here."
LISTED = 6  # a closing note names this many actions; the rest are counted
ERROR_CHARS = 300


@dataclass(frozen=True)
class TaskEnd:
    """How a task ended. ``why`` is in plain words, safe to show and to log."""

    kind: EndKind
    why: str = ""
    reconnect: dict[str, str] | None = None  # {"server_id", "name"} for auth_expired
    why_ar: str = ""  # the reason in Arabic, where it says more than the kind does

    def to_event(self) -> dict[str, Any]:
        event: dict[str, Any] = {"kind": self.kind, "why": self.why}
        return {**event, "reconnect": dict(self.reconnect)} if self.reconnect else event


STOPPED = TaskEnd("stopped", "You stopped this task.")
OUT_OF_TIME = TaskEnd("time", "The time for this task is up.")


def end_of(exc: BaseException) -> TaskEnd:
    """The end an exception stands for. Text SPA did not write never becomes the reason."""
    if isinstance(exc, Cancelled):
        return STOPPED
    if isinstance(exc, OutOfTime):
        return OUT_OF_TIME
    if isinstance(exc, OutOfSteps):
        return TaskEnd("steps", _sentence(exc.plain.removeprefix("Stopped: ")))
    if isinstance(exc, SignInEnded):
        arabic = _KEY_AR if exc.key else _SIGN_IN_AR
        who = {"server_id": exc.server_id, "name": exc.name}
        return TaskEnd("auth_expired", str(exc), who, arabic.format(name=exc.name))
    if isinstance(exc, BackendError):
        return TaskEnd("model", _model_trouble(error_text(exc)))
    return TaskEnd("error", f"Something went wrong inside SPA ({type(exc).__name__}).")


def error_text(exc: BaseException) -> str:
    """The error for the log and the Details of the chat. A model server can quote the request
    after the colon, so only what comes before it is kept."""
    if not isinstance(exc, BackendError):
        return end_of(exc).why
    said = scrub(str(exc)).split(": ", 1)[0].strip()
    return said.split("\n", 1)[0][:ERROR_CHARS]


def _model_trouble(error: str) -> str:
    if re.match(r"HTTP \d", error):
        return "The model returned an error."
    if error.startswith("Cannot reach model server"):
        return "The model is not answering."
    return _sentence(error or "The model did not answer.")


def _sentence(text: str) -> str:
    return f"{text[:1].upper()}{text[1:].rstrip('.')}."


# ---- the closing note --------------------------------------------------------------------------
_WORDS = {
    "en": {
        "stopped": "SPA stopped before finishing. {why}",
        "closed": "SPA closed while it was working on this.",
        "done": "Done: {names}.",
        "uncertain": "May have happened, so check before doing it again: {names}.",
        "nothing": "No action was completed.",
        "more": "{n} more",
        "comma": ", ",
    },
    "ar": {
        "stopped": "توقف SPA قبل إكمال المهمة. {why}",
        "closed": "أُغلق SPA أثناء عمله على هذه المهمة.",
        "done": "تم: {names}.",
        "uncertain": "ربما حدث، فتحقق قبل تكراره: {names}.",
        "nothing": "لم يكتمل أي إجراء.",
        "more": "و{n} غيرها",
        "comma": "، ",
    },
}
_WHY_AR: dict[EndKind, str] = {
    "steps": "لم تتقدم المهمة أو بلغت حد الخطوات.",
    "time": "انتهى وقت المهمة.",
    "model": "لم يرد النموذج.",
    "stopped": "أنت أوقفتها.",
    "auth_expired": "انتهت صلاحية تسجيل الدخول.",
    "error": "حدث خطأ داخل SPA.",
}
_SIGN_IN_AR = "انتهت صلاحية تسجيل الدخول إلى {name}."
_KEY_AR = "لم تقبل خدمة {name} مفتاحها."


def closing_note(end: TaskEnd, actions: Sequence[Action], request: str, warned: str = "") -> str:
    """What was done and what may have been, for the user and for the model's next task. An
    answer or a question needs one only for what is uncertain and not in ``warned``, the
    warning it already starts with."""
    language = "ar" if judge.is_arabic(request) else "en"
    words = _WORDS[language]
    if end.kind in ("done", "asked"):
        open_ = [a for a in actions if _uncertain(a) and a.tool not in warned]
        return _listed(open_, words) if open_ else ""
    why = end.why_ar or _WHY_AR[end.kind] if language == "ar" else end.why
    return f"{words['stopped'].format(why=why)} {_listed(actions, words)}"


def interrupted_note(actions: Sequence[Action], request: str) -> str:
    """The closing note of a task that SPA itself did not survive."""
    words = _WORDS["ar" if judge.is_arabic(request) else "en"]
    return f"{words['closed']} {_listed(actions, words)}"


def _uncertain(action: Action) -> bool:
    return action.state in ("pending", "uncertain")


def _listed(actions: Sequence[Action], words: dict[str, str]) -> str:
    done = _names([a for a in actions if a.state == "ok"], words)
    uncertain = _names([a for a in actions if _uncertain(a)], words)
    lines = [
        words[kind].format(names=names)
        for kind, names in (("done", done), ("uncertain", uncertain))
        if names
    ]
    return " ".join(lines) or words["nothing"]


def _names(actions: Sequence[Action], words: dict[str, str]) -> str:
    counts: dict[str, int] = {}
    for a in actions:
        name = f"{a.tool} ({a.target})" if a.target else a.tool
        counts[name] = counts.get(name, 0) + 1
    names = [f"{name} x{n}" if n > 1 else name for name, n in counts.items()]
    if len(names) > LISTED:
        names = [*names[-LISTED:], words["more"].format(n=len(names) - LISTED)]
    return words["comma"].join(names)


# ---- the end -----------------------------------------------------------------------------------
def settle_calls(turn: TurnState) -> None:
    """Give every tool call without a result one that says what became of it, right after the
    calls it was made with."""
    messages: list[Message] = []
    waiting: list[ToolCall] = []

    def settle() -> None:
        messages.extend(Message("tool", _result(turn, c), tool_call_id=c.id) for c in waiting)
        waiting.clear()

    for m in turn.messages:
        if m.role == "tool":
            waiting[:] = [c for c in waiting if c.id != m.tool_call_id]
        else:
            settle()
        messages.append(m)
        waiting.extend(m.tool_calls)
    settle()
    turn.messages[:] = messages


def _result(turn: TurnState, call: ToolCall) -> str:
    ran = turn.run.running
    if ran is None or ran.call_id != call.id:
        with contextlib.suppress(OSError):  # a full disk must not cost the user the chat too
            turn.audit.write("tool_skipped", task_id=turn.run.id, tool=call.name, reason=NOT_RUN)
        return NOT_RUN
    if ran.state == "failed":
        return "Error: this did not work. SPA stopped here."
    if not ran.acts:
        return "SPA stopped before it read the result."
    if ran.state == "ok":
        return "This was done. SPA stopped before it read the result."
    return "SPA stopped while this ran. It may have happened: check before doing it again."


def close_task(turn: TurnState, end: TaskEnd, answer: str = "") -> str:
    """End the task: mark its run and save the chat, once. Returns what the user reads: the
    answer with the closing note, or the note alone."""
    if turn.closed is not None:
        return turn.closed
    run, session = turn.run, turn.session
    settle_calls(turn)
    warned = judge.receipt_warning(run, turn.text)
    note = closing_note(end, run.actions, turn.text, warned if warned in answer else "")
    said = "\n\n".join(filter(None, (answer, note)))
    turn.closed = said
    run.asked = end.kind == "asked"
    run.cancelled = end.kind == "stopped"
    # A limit still ends with an answer, one that SPA doubts.
    run.completed = end.kind in ("done", "steps", "time")
    run.doubted = run.doubted or end.kind in ("steps", "time")
    run.answer = said if run.completed or run.asked else ""
    run.tainted_at_end = session.tainted
    kept = "\n\n".join(filter(None, (ask.written(answer, run.choices), note)))
    session.history = ContextPipeline.commit_turn(
        kept,
        turn.summary,
        turn.history,
        _without_nudges(turn.messages),
        turn.shown + turn.skill_note,
    )
    turn.save(list(session.history))
    return said


def _without_nudges(messages: list[Message]) -> list[Message]:
    kept: list[Message] = []
    for i, m in enumerate(messages):
        nudge = m.role == "user" and (
            m.content in (CANNOT_NUDGE, MARKUP_NUDGE, EMPTY_NUDGE)
            or m.content.startswith(judge.RETRY_START)
        )
        if i and nudge:
            kept.pop()  # the reply it answered
        else:
            kept.append(m)
    return kept
