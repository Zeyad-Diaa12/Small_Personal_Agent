"""Asking the user one question (ADR-0066).

The question becomes SPA's answer and the task ends there; the user's reply starts the next one
with the whole chat. Small models said "I need to ask the user" and went on guessing, because
every other tool does something.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from spa_model import ToolCall

from spa_core.tools.base import Tool, object_schema, text_param, tool

NAME = "ask_user"
MAX_CHOICES = 4
MAX_CHOICE_CHARS = 60
_PLACEHOLDERS = {
    "other",
    "another",
    "other option",
    "something else",
    "someone else",
    "none of the above",
    "custom",
    "type your own",
    "أخرى",
    "اخرى",
    "آخر",
    "اخر",
    "شخص آخر",
    "شيء آخر",
}


def _clean(text: str) -> str:
    return " ".join(text.split())


def _plain_question(question: str, rejected: list[str]) -> str:
    """Some models also write their rejected alternatives into the question itself."""
    if not rejected:
        return question
    text = _clean(question)
    for label in rejected:
        match = re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.I)
        if not match:
            continue
        prefix = text[: match.start()]
        first = re.split(r"(?<=[?؟])", prefix, maxsplit=1)[0]
        if first.endswith(("?", "؟")):
            text = first
            continue
        # Keep the question before a colon or parenthesized list, if present.
        stem = re.split(r"[:(]", prefix, maxsplit=1)[0].strip()
        arabic = "؟" in text
        if stem and len(stem) < len(prefix.strip()):
            text = stem + ("؟" if arabic else "?")
        else:
            text = "ما اختيارك؟" if arabic else "What would you like me to use?"
            break
    return text


def grounded(call: ToolCall, *, words: Iterable[str], values: Iterable[str]) -> ToolCall:
    """Check proposed answers before they enter tool events, history or the next prompt."""
    args = call.arguments
    if not args or "choices" not in args:
        return call
    raw = args["choices"]
    sources = [_clean(s) for s in words if s]
    exact = {_clean(s).casefold(): _clean(s) for s in values if s}
    choices: dict[str, str] = {}
    removed: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, str) or not (label := _clean(item)):
            continue
        key = label.casefold()
        if len(label) > MAX_CHOICE_CHARS or key.partition("(")[0].strip(".…! ") in _PLACEHOLDERS:
            removed.append(label)
            continue
        # Match a contiguous phrase, never part of a word, address or URL. Show the
        # spelling in the source, not one reconstructed by the model.
        match = re.compile(r"(?<![\w@./+\-])" + re.escape(label) + r"(?![\w/@+\-]|\.\w)", re.I)
        found = exact.get(key) or next((m.group() for s in sources if (m := match.search(s))), None)
        if found:
            choices.setdefault(key, found)
        else:
            removed.append(label)
    cleaned = dict(args)
    cleaned.pop("choices", None)
    if choices:
        cleaned["choices"] = list(choices.values())[:MAX_CHOICES]
    question = cleaned.get("question")
    if isinstance(question, str):
        cleaned["question"] = _plain_question(question, removed)
    return ToolCall(call.name, cleaned, None, call.id)


_WANTS_TO_ASK = re.compile(
    r"\b(?:ask|check with|confirm with) the user\b|سأل المستخدم",
    re.IGNORECASE,
)
TO_ASK = "To ask the user something, call ask_user with the question; nothing else asks them."


def wants_to_ask(text: str) -> bool:
    """Whether the model's own words say it should ask the user."""
    return _WANTS_TO_ASK.search(text) is not None


def asked(args: dict[str, Any]) -> tuple[str, list[str]]:
    """The question and its choices, each once and short."""
    # Keep generated paragraphs, indentation and fenced examples intact. Only
    # single-line questions use the same whitespace cleanup as choice labels.
    question = str(args.get("question") or "").strip().replace("\r\n", "\n")
    if "\n" not in question:
        question = _clean(question)
    raw = args.get("choices")
    cleaned = (" ".join(str(c).split()) for c in (raw if isinstance(raw, list) else []))
    choices = list(dict.fromkeys(c for c in cleaned if 0 < len(c) <= MAX_CHOICE_CHARS))
    return question, choices[:MAX_CHOICES]


def written(question: str, choices: list[str]) -> str:
    """The question as the chat keeps it."""
    return "\n".join([question, *(f"- {c}" for c in choices)])


def _ask(args: dict[str, Any]) -> str:
    question, _ = asked(args)
    return (
        "Asked the user. Their answer comes as the next message."
        if question
        else ("Error: the question is empty.")
    )


def ask_tools() -> list[Tool]:
    return [
        tool(
            NAME,
            "Ask one short question and wait when only the user can answer.",
            object_schema(
                ["question"],
                question=text_param("One short question, in the user's language."),
                choices={
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Only quote user input, saved facts or found apps. No Other.",
                },
            ),
            risk="read_only",
            run=_ask,
        )
    ]
