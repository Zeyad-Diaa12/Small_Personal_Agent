"""Is the user's own data in what a call would send? (ADR-0041)

Two plain checks: an About you value or saved fact written into the call, and text that is only
what the user themselves wrote in the chat. Neither catches a paraphrase; ADR-0041 says so.
"""

from __future__ import annotations

import re
from pathlib import Path

MIN_VALUE = 3  # a three-letter name counts; "he" would match too much ordinary text


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def mentions(text: str, values: tuple[str, ...]) -> bool:
    """Whether ``text`` contains one of ``values`` as whole words, ignoring case and spacing."""
    flat = _flat(text)
    return any(
        re.search(rf"(?<!\w){re.escape(v)}(?!\w)", flat)
        for v in map(_flat, values)
        if len(v) >= MIN_VALUE
    )


def _loose(text: str) -> str:
    """Lower case, with runs of spaces, underscores and hyphens read as one space."""
    return re.sub(r"[\s_-]+", " ", text).strip().casefold()


def names_path(path: Path, user_words: str) -> bool:
    """Whether the user gave both this new file's (or folder's) name and its folder, as whole
    words in their own messages (ADR-0027 note, 2026-12-05). A paraphrase does not count."""
    said = _loose(user_words)
    parts = (_loose(path.name), _loose(path.parent.name))
    return all(p and re.search(rf"(?<!\w){re.escape(p)}(?!\w)", said) for p in parts)


MIN_OWN = 8  # shorter pieces of the user's text could spell out other data, call by call


def own_words(text: str | None, user_words: str) -> bool:
    """Whether ``text`` is something the user wrote in the chat themselves: whole words of
    theirs, at least ``MIN_OWN`` characters long."""
    flat = _flat(text or "")
    if len(flat) < MIN_OWN:
        return False
    return re.search(rf"(?<!\w){re.escape(flat)}(?!\w)", _flat(user_words)) is not None
