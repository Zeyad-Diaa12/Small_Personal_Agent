"""Two short questions for the loaded model (ADR-0054): which way a request probably goes, and
whether a task really worked.

Each is one multiple-choice question answered with a single letter, so it costs one token. A
backend that cannot say how likely each letter is (a cloud model), or a question that fails,
leaves SPA working as it would without it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from spa_model import BackendError, ModelBackend

from spa_core.agent.state import TaskRun
from spa_core.shared.intents import (
    asks_to_commit,
    claims_done,
    offers_to_act,
    only_offers_more,
)
from spa_core.tools.discovery import operation

_SYSTEM = (
    "Apply the supplied criterion to the supplied evidence. Choose exactly one listed option. "
    "Respond with only its uppercase letter, with no explanation or reasoning."
)
_ARABIC = re.compile(r"[؀-ۿ]")


def _ask(
    backend: ModelBackend, evidence: dict[str, Any], criterion: str, options: dict[str, str]
) -> dict[str, float] | None:
    """How likely the model finds each option, or None when it cannot say."""
    choose = getattr(backend, "choose", None)
    if choose is None:
        return None
    question = {
        "evidence": evidence,
        "criterion": criterion,
        "options": [
            {"letter": chr(ord("A") + i), "description": f"{name}: {meaning}"}
            for i, (name, meaning) in enumerate(options.items())
        ],
    }
    try:
        chances = choose(_SYSTEM, json.dumps(question, ensure_ascii=False), len(options))
    except BackendError:
        return None
    return None if chances is None else dict(zip(options, chances, strict=True))


# ---- routing ------------------------------------------------------------------------------------

_ROUTE_QUESTION = "Which part of a desktop assistant should handle this request?"
_ROUTES = {
    "chat": "can be answered from general knowledge or writing skill alone; nothing on the "
    "computer or the internet is needed",
    "files": "needs reading or changing files or folders on this computer",
    "web": "needs information from the internet, or doing something on a website",
    "app": "needs operating an installed program or a Windows setting by clicking and typing in "
    "its window",
}
_CONNECTED_ROUTE = (
    "needs a connected service or MCP tool (such as email, calendar, messaging, docs, issues, "
    "or cloud apps) rather than clicking a desktop app window"
)
_HINTS = {
    "chat": "this can probably be answered without any tool",
    "files": "this is probably about files on this computer",
    "web": "this probably needs the internet",
    "app": "this probably needs a program on this computer",
    "connected": "this can probably use a connected MCP tool (check connected tools or "
    "find_tools before computer use)",
}
ROUTE_SURE = 0.9  # below this, no guess is passed on


def route(backend: ModelBackend, request: str, *, has_mcp: bool = False) -> str | None:
    """Which way ``request`` probably goes, or None when the model is not sure."""
    options = {**_ROUTES, "connected": _CONNECTED_ROUTE} if has_mcp else _ROUTES
    chances = _ask(backend, {"request": request[:1500]}, _ROUTE_QUESTION, options)
    if not chances:
        return None
    best = max(chances, key=lambda name: chances[name])
    return best if chances[best] >= ROUTE_SURE else None


def hint(way: str) -> str:
    """The line added to what the model reads. It is SPA's, never the user's: it is not saved
    to the chat and permission rules do not read it."""
    return f"\n\n[SPA's guess from this message alone: {_HINTS[way]}.]"


# ---- did it work? -------------------------------------------------------------------------------

_DONE_QUESTION = (
    "Did the assistant actually complete the user's request? Judge from the tool results, "
    "not from what the final answer claims."
)
_DONE = {
    "true": "the tool results show the whole request was carried out correctly",
    "false": "something requested is missing, wrong, failed, or not shown by the tool results",
}
# Narrow observational evidence question for gray-zone outcomes (ADR-0072: Evidence Questions,
# Not Verdict Questions): asks what the tool results objectively show, reduced in code.
_ERROR_EVIDENCE_QUESTION = (
    "Looking ONLY at the tool results (ignoring the final answer), do the tool results still "
    "show an unresolved error, validation failure, or missing requested item that was not fixed "
    "by a later step?"
)
_YES_NO = {
    "yes": "an error, rejection, or missing requirement remains unresolved in the tool results",
    "no": "no unresolved error or missing requirement remains in the tool results",
}
# Whether an answer offers or describes what the user had asked for instead of doing it
# (ADR-0070, 2026-12-25). An offer of extra work and a choice only the user can make have a way
# out of their own: they must still reach the user.
_LEFT_QUESTION = "The assistant has stopped. What should happen next?"
_LEFT = {
    "finished": "what the user asked for was done or answered, or the user only wanted to talk",
    "act": "the user asked for something to be done on the computer, and the assistant only "
    "described it, or offered to do it, instead of doing it",
    "user": "the next step goes beyond what the user asked for, or only the user can decide it",
}
# A task that took no step, in a chat where SPA works in a window or on a page.
_WANTED_QUESTION = "What does the user's latest message ask for?"
_WANTED = {
    "act": "to do something on the computer now, go on with it, or check how something there is "
    "now",
    "talk": "nothing on the computer: thanks, small talk, an opinion, an explanation, or "
    "something the earlier messages already say",
}
GRAY_ZONE_CEIL = 0.50
ERROR_EVIDENCE_DOUBT = 0.60
# Per model, the chance of "done" under which SPA says it is not sure. Measured on task runs
# (docs/research/2026-12-10-harness-review.md); a model that is not listed is not asked.
DOUBT_BELOW: dict[str, float] = {"qwen3.5-2b": 0.05, "qwen3.5-4b": 0.05, "gemma-4-e2b": 0.05}
# From which chances an answer stops short of the work: that it offers or describes it, and under
# which one that it is done. Then the chance that a message asks for a step at all. Measured
# 2026-12-25 on made-up chats: the 2B model finds its own work done nearly always, and Gemma sent
# back 3 of 13 good answers.
STOPS_SHORT: dict[str, tuple[float, float]] = {"qwen3.5-4b": (0.45, 0.50)}
WANTS_STEP: dict[str, float] = {
    "qwen3.5-2b": 0.70,
    "qwen3.5-4b": 0.70,
    "gemma-4-e2b": 0.70,
}
_MAX_STEPS = 20
Status = Literal["ok", "failed", "not_run", "unconfirmed", "skipped"]


@dataclass(frozen=True)
class Step:
    """One tool call of the task, as the check sees it."""

    tool: str
    arguments: dict[str, Any] | None
    result: str
    status: Status
    mutation: bool = False
    repeat: bool = False  # refused because this exact action had already succeeded

    def record(self) -> dict[str, Any]:
        # Nested forms and MCP payloads can exceed the judge's entire context.
        raw = json.dumps(self.arguments or {}, ensure_ascii=False)
        return {
            "tool": self.tool,
            "arguments": self.arguments or {} if len(raw) <= 600 else raw[:600] + "…",
            "ok": self.status == "ok",
            "status": self.status,
            "result": self.result[:700],
        }


def unresolved(steps: Sequence[Step]) -> Step | None:
    """A successful observation is not proof of an unrelated change."""
    # An unconfirmed write may have succeeded. Even another successful write
    # cannot establish its effect. Failed (never applied) calls can be corrected.
    for step in reversed(steps):
        if step.status == "unconfirmed":
            return step
    for step in reversed(steps):
        if step.mutation and step.status in ("failed", "ok"):
            if step.status == "failed":
                return step
            break
    for step in reversed(steps):
        if step.repeat:
            continue
        if step.status != "ok":
            return step
        if step.tool != "find_tools":
            break
    return None


def needs_observation(steps: Sequence[Step], available_tools: Sequence[str]) -> bool:
    """True when an unconfirmed desktop/browser action has not been followed by a fresh
    read-only observation and the corresponding reader tool is available (ADR-0070)."""
    pending = unresolved(steps)
    if pending is None or pending.status != "unconfirmed":
        return False
    if pending.tool.startswith("computer__"):
        reader = "computer__get_window_state"
    elif pending.tool.startswith("browser_"):
        reader = "browser_read"
    else:
        return False
    if reader not in available_tools:
        return False
    idx = next((i for i in range(len(steps) - 1, -1, -1) if steps[i] is pending), -1)
    return idx >= 0 and not any(s.tool == reader and s.status == "ok" for s in steps[idx + 1 :])


def _tool_name(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "", raw[:64]) or "tool"


def is_arabic(request: str) -> bool:
    """Whether SPA's own lines about this request are in Arabic."""
    return bool(_ARABIC.search(request))


def receipt_warning(run: TaskRun, request: str) -> str:
    """The line that names the actions SPA could not confirm, or "" when there is none."""
    actions = list(dict.fromkeys(_tool_name(s.tool) for s in run.steps if s.uncertain_effect))
    if not actions:
        return ""
    names = ", ".join(actions[:3])
    if is_arabic(request):
        return f"SPA غير متأكد من نتيجة الإجراء ({names}). تحقق منها قبل تكراره."
    return f"SPA is not sure whether the action took effect ({names}). Check before retrying."


def with_receipt_warning(run: TaskRun, request: str, answer: str) -> str:
    """Put the executor's evidence ahead of any unsupported model claim."""
    warning = receipt_warning(run, request)
    return warning + "\n\n" + answer.removesuffix(unsure(request)) if warning else answer


def unbacked_claim(run: TaskRun, request: str, answer: str) -> bool:
    """The answer says something was sent, paid or the like, and SPA saw no step of this task
    commit it: a model said an email was sent after it pressed the button that opens a new
    one (2026-12-14). Code, not the judging model, which agreed with it."""
    steps = run.steps
    if not steps or any(s.commit and s.ok for s in steps):
        return False
    if asks_to_commit(request) and claims_done(answer):
        return True
    # Creating a local draft/file is different from creating a remote resource.
    # Require positive completion language and evidence of a discovery-only route.
    return (
        any(s.discovery for s in steps)
        and operation(request).startswith("create ")
        and bool(re.search(r"\b(created|scheduled|booked|filed|added)\b", answer, re.I))
        and not re.search(r"\b(not|never|cannot|couldn't|failed|unable|before|yet)\b", answer, re.I)
    )


def may_have_sent(run: TaskRun) -> bool:
    """Whether a step may have sent something, which SPA can neither confirm nor rule out."""
    return any(s.may_have_sent for s in run.steps)


def with_claim_warning(run: TaskRun, request: str, answer: str) -> str:
    """Say first what SPA saw when the answer claims something SPA saw no step commit. It
    never says that nothing was sent: what it saw is all it knows."""
    if not unbacked_claim(run, request, answer):
        return answer
    run.doubted = True
    arabic = is_arabic(request)
    if may_have_sent(run):
        warning = (
            "لم يتمكن SPA من تأكيد إرسال هذا. تحقق قبل تكرار الأمر."
            if arabic
            else "SPA could not confirm that this was sent. Check before doing it again."
        )
    elif arabic:
        warning = (
            "لم ير SPA أي علامة على إرسال أو تقديم أو دفع أو طلب أي شيء في هذه المهمة، "
            "فتحقق قبل الاعتماد على هذا الرد أو تكرار الأمر."
        )
    elif operation(request).startswith("create "):
        warning = "SPA found no evidence that the requested change was made."
    else:
        warning = (
            "SPA saw no sign that anything was sent, submitted, paid or ordered in this task, "
            "so check before relying on this answer or doing it again."
        )
    return warning + "\n\n" + answer


def progress(steps: Sequence[Step], run: TaskRun | None = None) -> str:
    """Task-local, bounded control state for the model (ADR-0070, ADR-0072).

    Surfaces confirmed artifacts, active cross-step schema reminders, and recent mutation status
    without copying raw untrusted tool output into system text.
    """
    parts: list[str] = []
    if run is not None and run.artifacts:
        parts.append("Known targets: " + "; ".join(run.artifacts[-6:]))
    if run is not None and run.schema_mistakes:
        hints = [f"{_tool_name(k)} ({v})" for k, v in list(run.schema_mistakes.items())[-2:]]
        parts.append("Avoid prior argument errors: " + "; ".join(hints))
    recent = [s for s in steps if s.mutation][-3:] if steps else []
    if recent:
        states = ", ".join(f"{_tool_name(s.tool)} {s.status}" for s in recent)
        line = f"Recent actions (call status only): {states}. Verify the requested outcome."
        if pending := unresolved(steps):
            if pending.status == "unconfirmed":
                line += (
                    f" {_tool_name(pending.tool)} may already have taken effect. Do not repeat it. "
                    "Check the affected item. If unclear, report uncertainty."
                )
            else:
                line += " Keep completed fields. Inspect the failed target before changing method."
        parts.append(line)
    return ("\n" + "\n".join(parts)) if parts else ""


def _build_evidence(
    said: Sequence[str],
    steps: Sequence[Step],
    changes: Sequence[dict[str, Any]],
    answer: str,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"request": said[-1][:1500] if said else ""}
    if len(said) > 1:
        evidence["earlier_messages"] = [m[:500] for m in said[-4:-1]]
    evidence["steps"] = [s.record() for s in steps[-_MAX_STEPS:]]
    if changes:
        evidence["files_changed"] = list(changes[:_MAX_STEPS])
    evidence["final_answer"] = answer[:1200]
    return evidence


def chance_done(
    backend: ModelBackend,
    said: Sequence[str],
    steps: Sequence[Step],
    changes: Sequence[dict[str, Any]],
    answer: str,
) -> float | None:
    """How likely the task was completed, from what the user typed, what the tools returned
    and what changed; None when the model cannot say."""
    evidence = _build_evidence(said, steps, changes, answer)
    chances = _ask(backend, evidence, _DONE_QUESTION, _DONE)
    return None if chances is None else chances["true"]


def left_undone(
    backend: ModelBackend, said: Sequence[str], steps: Sequence[Step], answer: str
) -> float | None:
    """How likely the answer offers or describes what the user had already asked for, instead
    of doing it; None when the model cannot say."""
    chances = _ask(backend, _build_evidence(said, steps, (), answer), _LEFT_QUESTION, _LEFT)
    return None if chances is None else chances["act"]


def wants_action(backend: ModelBackend, said: Sequence[str]) -> float | None:
    """How likely the user's latest message asks for a step on the computer, a look included;
    None when the model cannot say."""
    evidence = {"earlier_messages": [m[:500] for m in said[-4:-1]], "latest": said[-1][:1500]}
    chances = _ask(backend, evidence, _WANTED_QUESTION, _WANTED)
    return None if chances is None else chances["act"]


def unresolved_error_chance(
    backend: ModelBackend,
    said: Sequence[str],
    steps: Sequence[Step],
    changes: Sequence[dict[str, Any]],
    answer: str,
) -> float | None:
    """Observational evidence question (ADR-0072): probability that tool results still show an
    unresolved error or missing requirement."""
    evidence = _build_evidence(said, steps, changes, answer)
    chances = _ask(backend, evidence, _ERROR_EVIDENCE_QUESTION, _YES_NO)
    return None if chances is None else chances["yes"]


def evidence_doubted(
    chance: float, threshold: float, *, error_evidence: float | None = None
) -> bool:
    """Deterministic code reducer over outcome and observational evidence (ADR-0072)."""
    if chance < threshold:
        return True
    return error_evidence is not None and error_evidence >= ERROR_EVIDENCE_DOUBT


def finish_hook(
    run: TaskRun,
    done: Sequence[Step],
    tools: Sequence[str],
    request: str,
    answer: str,
    fired: set[str],
) -> tuple[str, str] | None:
    """Ordered pre-finish verification hooks (ADR-0072: Stop Hook Auto-Continue).

    Returns ``(hook_name, note_for_model)`` for the first hook that should continue the loop
    once, or ``None`` when the answer may proceed to the outcome judge.
    """
    if needs_user(answer):
        return None
    # Asking the model to go on is what repeats an action that may already have happened.
    if (
        "claim_unbacked" not in fired
        and not may_have_sent(run)
        and unbacked_claim(run, request, answer)
    ):
        return "claim_unbacked", CLAIM_NOTE
    if "observe_pending" not in fired and needs_observation(done, tools):
        return "observe_pending", OBSERVE_NOTE
    return None


def stops_short(
    backend: ModelBackend,
    run: TaskRun,
    said: Sequence[str],
    steps: Sequence[Step],
    answer: str,
    *,
    follows_work: bool,
) -> bool:
    """Whether the answer offers or describes what the user asked for, or, right after work in a
    window or on a page (``follows_work``), tells how things are there without having looked.
    Never after a step that may not happen twice."""
    if not hasattr(backend, "choose") or not said or needs_user(answer) or run.rejected:
        return False
    if any(s.commit or s.may_have_sent or s.uncertain_effect for s in run.steps):
        return False
    model = backend.info().model.lower()
    if not steps:
        wanted = WANTS_STEP.get(model) if follows_work else None
        return wanted is not None and (wants_action(backend, said) or 0.0) >= wanted
    if model not in STOPS_SHORT:
        return False
    offered, finished = STOPS_SHORT[model]
    if (left_undone(backend, said, steps, answer) or 0.0) < offered:
        return False
    done = chance_done(backend, said, steps, (), answer)
    return done is not None and done < finished


def doubt_below(backend: ModelBackend) -> float | None:
    """The loaded model's threshold, or None when it cannot be asked or none was measured."""
    if not hasattr(backend, "choose"):
        return None
    return DOUBT_BELOW.get(backend.info().model.lower())


def may_retry(run: TaskRun, tainted: bool) -> bool:
    """Whether doing the task again can neither repeat something nor be steered by others:
    no outside text, nothing rejected, and nothing changed yet (even a file change that can be
    undone could be made twice, such as a line added to a file)."""
    return not tainted and not run.rejected and run.repeatable and not run.journal.changes


def asks_user(answer: str) -> bool:
    """Whether the answer asks the user something. The question mark may come before a list of
    choices, and a question must reach the user, never be judged as a task left undone."""
    return "?" in answer or "؟" in answer


def needs_user(answer: str) -> bool:
    """Whether the answer asks something only the user can say. An offer to go on, or of more
    help, does not: a claim in front of it is checked like any other (2026-12-25)."""
    return asks_user(answer) and not (only_offers_more(answer) or offers_to_act(answer))


RETRY_START = "Check your work before finishing."


CLAIM_NOTE = (
    f"{RETRY_START} SPA saw no sign that anything was sent, submitted, paid or ordered in "
    "this task, so what your answer says was done has no evidence. Check the requested "
    "service for a receipt. Do not repeat an uncertain action. If it was done in an earlier "
    "message, or it is not done, say exactly that."
)

STOPPED_NOTE = (
    f"{RETRY_START} The user asked for this to be done, and your answer only describes it or "
    "offers it. Look at the window or page as it is now and do what is still missing. SPA itself "
    "asks the user before anything sensitive, so do not ask whether to go on. If it cannot be "
    "done, or only the user can decide something, say exactly that. Say only what your tools "
    "showed."
)

OBSERVE_NOTE = (
    f"{RETRY_START} The last action was not confirmed yet. Read the window or page now "
    "(do not repeat the action) to observe what actually happened, then tell the user honestly "
    "whether it completed, failed, or is still in progress."
)


def retry_note(request: str) -> str:
    return (
        f"{RETRY_START} The user asked:\n{request[:1500]}\n\nThe tool results do not show that "
        "all of it was done. Look at what is there now, do only what is still missing (never "
        "repeat something that already worked), then answer in the language of the user's "
        "request. If only the user can tell you something you need, ask them instead of guessing."
    )


def checking(request: str) -> str:
    """What the user sees while SPA goes over a task again."""
    return "سأتحقق من ذلك مرة أخرى." if is_arabic(request) else "Let me check that once more."


def unsure(request: str) -> str:
    """The line added to an answer SPA doubts."""
    if is_arabic(request):
        return "\n\n(SPA غير متأكد من أن المهمة اكتملت. من فضلك تحقق.)"
    return "\n\n(SPA is not sure this is finished. Please check.)"
