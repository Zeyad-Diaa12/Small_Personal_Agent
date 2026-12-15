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
FACT_CATEGORIES = ("fact", "preference", "environment", "workflow")
EPISODE_CHARS = 300
EPISODES_PROMPT_CHARS = 500
MAX_EPISODES_RECALL = 3
MAX_ACTIVE_EPISODES = 100
MAX_SUGGESTIONS = 20
UNDO_KEPT = 50

# Error fixes must never store shell execution commands, URLs, or external hosts (ADR-0046).
_UNSAFE_FIX = re.compile(
    r"(?i)(\brun_command\b|https?://|ftp://|\bwww\.|\bcurl\b|\bwget\b|"
    r"\binvoke-webrequest\b|\bpowershell\b|\bcmd\.exe\b|\brm\s+-rf\b|\bdel\s+/)"
)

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


def check_category(category: str) -> str:
    """Normalize a memory fact category, defaulting unknown values to ``fact``."""
    cat = (category or "fact").strip().lower()
    return cat if cat in FACT_CATEGORIES else "fact"


def has_unsafe_fix_pattern(text: str) -> bool:
    """Whether ``text`` contains shell commands or external URLs disallowed in error fixes."""
    return bool(_UNSAFE_FIX.search(text or ""))


def check_episode_text(text: str, *, kind: str = "error_fix") -> str:
    """Validate an episodic lesson or error fix against length, secret, and safety rules."""
    cleaned = check_text(text, EPISODE_CHARS)
    if not cleaned:
        raise MemoryRefused("Nothing to save as a lesson.")
    if kind in ("error_fix", "lesson") and has_unsafe_fix_pattern(cleaned):
        raise MemoryRefused(
            "Lessons and fixes cannot contain shell commands or external web addresses."
        )
    return cleaned


_GENERIC_TASK_WORDS = frozenset(
    {
        "open",
        "close",
        "run",
        "start",
        "launch",
        "send",
        "read",
        "write",
        "save",
        "check",
        "find",
        "list",
        "show",
        "get",
        "make",
        "create",
        "edit",
        "delete",
        "remove",
        "move",
        "copy",
        "use",
        "using",
        "used",
        "help",
        "please",
        "task",
        "file",
        "files",
        "folder",
        "folders",
        "app",
        "apps",
        "page",
        "site",
        "window",
        "text",
        "data",
        "item",
        "items",
        "new",
        "last",
        "next",
        "first",
    }
)


def _stem_token(word: str) -> str:
    """Light suffix folding so plurals and simple verb forms match (reports -> report)."""
    if len(word) >= 6 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) >= 6 and word.endswith("ing"):
        return word[:-3]
    if len(word) >= 5 and word.endswith("es") and word[-3] in "sxzho":
        return word[:-2]
    if len(word) >= 5 and word.endswith("ed"):
        return word[:-2]
    if len(word) >= 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


GENERIC_TASK_STEMS = frozenset(_stem_token(w) for w in _GENERIC_TASK_WORDS)


def meaningful_tokens(text: str) -> frozenset[str]:
    """Lowercase stemmed content tokens, omitting short filler and common stop words."""
    return frozenset(
        _stem_token(w)
        for w in re.findall(r"\w+", text.casefold())
        if (len(w) > 2 or w.isdigit()) and w not in _COMMON
    )


def fts_query(text: str) -> str | None:
    """Plain words as quoted FTS5 terms joined with OR, omitting common stop words."""
    words = [
        w
        for w in re.findall(r"\w+", text.casefold())
        if (len(w) > 2 or w.isdigit()) and w not in _COMMON
    ]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words[:16])) or None
