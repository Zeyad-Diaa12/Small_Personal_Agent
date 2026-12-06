"""Memory schema metadata, secret filtering, and FTS5 query helpers (ADR-0036, ADR-0044)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SECRET = re.compile(
    r"(?i)(password|passwort|passcode|\bpin\b|api[_ -]?key|secret|token|private key|"
    r"-----BEGIN|\b(?:\d[ -]?){13,19}\b|\biban\b)"
)


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    limit: int
    agent: bool  # whether SPA may set it (short, one-line fields only)
    hint: str = ""
    choices: tuple[str, ...] = ()


PROFILE: tuple[Field, ...] = (
    Field("name", "Name", 80, True, "Your full name."),
    Field("preferred_name", "What SPA calls you", 80, True, "A first name or nickname."),
    Field("pronouns", "Pronouns", 80, True, choices=("he/him", "she/her")),
    Field("job_title", "Job title", 80, True),
    Field("location", "Where you are", 80, True, "A city or country, for time and places."),
    Field("languages", "Languages", 80, True),
    Field("interests", "Likes and interests", 200, True),
    Field("about", "About you", 600, False, "Anything SPA should know. Only you can edit it."),
    Field("reply_style", "How SPA should reply", 300, False, "Only you can edit it."),
)
FIELDS = {f.key: f for f in PROFILE}
AGENT_FIELDS = tuple(f.key for f in PROFILE if f.agent)

ALL_FACTS_CHARS = 1500
FACTS_RANKED = 8
FACT_CHARS = 300
UNDO_KEPT = 50

STARTER_TASKS = ("Email", "Music", "Video", "Notes", "Chat", "Calendar", "Maps", "Web browser")
MAX_DEFAULTS = 30
TASK_CHARS, APP_CHARS, URL_CHARS = 40, 80, 200
BROWSERS = {"edge": "Edge", "chrome": "Chrome", "brave": "Brave", "firefox": "Firefox"}
BROWSER_NAMES = {
    **{k: k for k in BROWSERS},
    **{v.lower(): k for k, v in BROWSERS.items()},
    "microsoft edge": "edge",
    "google chrome": "chrome",
    "mozilla firefox": "firefox",
}

_COMMON_WORDS = (
    "the and for are but not you your with this that what which who how why when where was "
    "were has have had can could would should will did does about from they them their its "
    "into than then there here some any all just also very mine"
)
_COMMON = frozenset(_COMMON_WORDS.split())


def describe_default(d: dict[str, str]) -> str:
    """Format a default entry, e.g. ``Music → Spotify``."""
    target = d["app"] or d["url"]
    where = f" in {BROWSERS[d['browser']]}" if d.get("browser") else ""
    return f"{d['task']} → {target}{where}"


class MemoryRefused(ValueError):
    pass


def check_text(text: str, limit: int, *, one_line: bool = True) -> str:
    """Return cleaned text, or raise ``MemoryRefused`` on secrets or excess length."""
    text = " ".join(text.split()) if one_line else text.strip()
    if len(text) > limit:
        raise MemoryRefused(f"That is longer than {limit} characters.")
    if _SECRET.search(text):
        raise MemoryRefused(
            "This looks like a password, key or card number; SPA never stores secrets."
        )
    return text


def fts_query(text: str) -> str | None:
    """Plain words as quoted FTS5 terms joined with OR, omitting common stop words."""
    words = [
        w
        for w in re.findall(r"\w+", text.casefold())
        if (len(w) > 2 or w.isdigit()) and w not in _COMMON
    ]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words[:16])) or None
