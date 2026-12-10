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
from typing import Any

from spa_model import BackendError, ModelBackend

from spa_core.agent.state import TaskRun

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
_HINTS = {
    "chat": "this can probably be answered without any tool",
    "files": "this is probably about files on this computer",
    "web": "this probably needs the internet",
    "app": "this probably needs a program on this computer",
}
ROUTE_SURE = 0.9  # below this, no guess is passed on


def route(backend: ModelBackend, request: str) -> str | None:
    """Which way ``request`` probably goes, or None when the model is not sure."""
    chances = _ask(backend, {"request": request[:1500]}, _ROUTE_QUESTION, _ROUTES)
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
# Per model, the chance of "done" under which SPA says it is not sure. Measured on task runs
# (docs/research/2026-12-10-harness-review.md); a model that is not listed is not asked.
DOUBT_BELOW: dict[str, float] = {"qwen3.5-2b": 0.05, "qwen3.5-4b": 0.05, "gemma-4-e2b": 0.05}
_MAX_STEPS = 20
_FAILED = ("Error", "The user rejected", "Not run")


@dataclass(frozen=True)
class Step:
    """One tool call of the task, as the check sees it."""

    tool: str
    arguments: dict[str, Any] | None
    result: str

    def record(self) -> dict[str, Any]:
        arguments = {
            name: value[:300] if isinstance(value, str) else value
            for name, value in (self.arguments or {}).items()
        }
        return {
            "tool": self.tool,
            "arguments": arguments,
            "ok": not self.result.startswith(_FAILED),
            "result": self.result[:700],
        }


def chance_done(
    backend: ModelBackend,
    said: Sequence[str],
    steps: Sequence[Step],
    changes: Sequence[dict[str, Any]],
    answer: str,
) -> float | None:
    """How likely the task was completed, from what the user typed, what the tools returned
    and what changed; None when the model cannot say."""
    evidence: dict[str, Any] = {"request": said[-1][:1500] if said else ""}
    if len(said) > 1:
        evidence["earlier_messages"] = [m[:500] for m in said[-4:-1]]
    evidence["steps"] = [s.record() for s in steps[-_MAX_STEPS:]]
    if changes:
        evidence["files_changed"] = list(changes[:_MAX_STEPS])
    evidence["final_answer"] = answer[:1200]
    chances = _ask(backend, evidence, _DONE_QUESTION, _DONE)
    return None if chances is None else chances["true"]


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


RETRY_START = "Check your work before finishing."


def retry_note(request: str) -> str:
    return (
        f"{RETRY_START} The user asked:\n{request[:1500]}\n\nThe tool results do not show that "
        "all of it was done. Look at what is there now, do only what is still missing (never "
        "repeat something that already worked), then answer in the language of the user's "
        "request. If only the user can tell you something you need, ask them instead of guessing."
    )


def checking(request: str) -> str:
    """What the user sees while SPA goes over a task again."""
    return "سأتحقق من ذلك مرة أخرى." if _ARABIC.search(request) else "Let me check that once more."


def unsure(request: str) -> str:
    """The line added to an answer SPA doubts."""
    if _ARABIC.search(request):
        return "\n\n(SPA غير متأكد من أن المهمة اكتملت. من فضلك تحقق.)"
    return "\n\n(SPA is not sure this is finished. Please check.)"
