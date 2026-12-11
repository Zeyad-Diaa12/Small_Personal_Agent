"""Prompt-block tag shielding and recursive string clipping helpers."""

from __future__ import annotations

import re
from typing import Any

_TAG = re.compile(
    r"<\s*(/?)\s*(skill|about_user|notes|earlier_messages|earlier_chat|web_page|past_lessons"
    r"|selected_text|watch_event)",
    re.IGNORECASE,
)

# Shared marker included in both browser and computer-use no-change action reports (ADR-0016).
NO_CHANGE_MARK = "Nothing changed"


def shield(text: str) -> str:
    """``text`` with any tag of SPA's own prompt blocks (opening or closing) made inert (a
    zero-width space after ``<``), so only SPA's own blocks count: use_skill's skill, the
    user's profile and saved facts, recalled messages, the chat summary, past lessons, text
    the user selected in another app and what a watch saw (ADR-0032, ADR-0034, ADR-0036,
    ADR-0047, ADR-0059, ADR-0060)."""
    return _TAG.sub(lambda m: f"<{m.group(1)}\u200b{m.group(2)}", text)


def clip_strings(value: Any, limit: int) -> Any:
    """``value`` with every string cut to ``limit`` characters."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {k: clip_strings(v, limit) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clip_strings(v, limit) for v in value]
    return value
