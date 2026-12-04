"""Is the user's own data in what a call would send? (ADR-0041)

Two plain checks: an About you value or saved fact written into the call, and text that is only
what the user themselves wrote in the chat. Neither catches a paraphrase; ADR-0041 says so.
"""

from __future__ import annotations

import re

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


def own_words(text: str | None, user_words: str) -> bool:
    """Whether ``text`` is something the user wrote in the chat themselves."""
    if not text or not text.strip():
        return False
    return _flat(text) in _flat(user_words)
