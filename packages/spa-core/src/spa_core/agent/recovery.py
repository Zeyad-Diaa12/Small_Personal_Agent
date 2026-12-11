"""Structured error classification, normalized signatures, and past-fix advisor (ADR-0046).

Turns raw tool failures into a small taxonomy with a one-line recovery hint and, when a matching
fix already worked on this computer, appends it as untrusted past data (zero cost on happy steps).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from spa_core.shared.text import shield
from spa_core.storage.memory import Memory

_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        # First: the page's own words come with this error and must not set the category.
        "COVERED",
        re.compile(r"(?i)^error: the element did not take the action"),
        (
            "Something on the page is on top of that element: close it with one of its own "
            "buttons, pick one of its items, or use another element."
        ),
    ),
    (
        "VERIFICATION_FAILED",
        re.compile(r"(?i)verification failed"),
        (
            "The expected state on disk or in the app did not match; "
            "inspect the current state before retrying."
        ),
    ),
    (
        "INVALID_ARGS",
        re.compile(
            r"(?i)(invalid arguments|not a json object|required property|is not of type|"
            r"absolute path|empty command|invalid .*argument)"
        ),
        "Check the tool's parameter names and types (use full absolute paths where required).",
    ),
    (
        "STALE_STATE",
        re.compile(
            r"(?i)(stale|changed since|old page|label changed|element.*detached|"
            r"read the window again|read the page again|no longer on the page|not on the page now)"
        ),
        "Use a number listed with this error, or read the window or page again for fresh numbers.",
    ),
    (
        "PERMISSION_OR_LOCKED",
        re.compile(
            r"(?i)(permission denied|access is denied|blocked by spa|being used by another process|"
            r"winerror 32|winerror 5|eacces|eperm|read-only|not inside your allowed folders|"
            r"cannot access)"
        ),
        (
            "Do not repeat the same blocked or locked call; "
            "choose an allowed path or explain the block to the user."
        ),
    ),
    (
        "ENVIRONMENT_MISSING",
        re.compile(
            r"(?i)(is not recognized as|command not found|no module named|not installed|"
            r"enoent.*(?:python|node|npm|pnpm|git|uv)|there is no tool named|could not find .*app)"
        ),
        (
            "Check what tools or commands are available (or use find_tools) "
            "before trying an alternative."
        ),
    ),
    (
        "EXTERNAL_RATE_OR_BLOCK",
        re.compile(
            r"(?i)(http\s*(?:401|403|429|500|502|503)|rate limit|timed out|timeout|"
            r"connection refused|captcha|sign in required)"
        ),
        (
            "The external service rejected or timed out; "
            "try a different source or tell the user clearly."
        ),
    ),
    (
        "NOT_FOUND",
        re.compile(r"(?i)no (control|text field) (in this window )?is labelled"),
        (
            "Use a name from the list in this error, or read the window with a query for the "
            "word you need."
        ),
    ),
    (
        "NOT_FOUND",
        re.compile(
            r"(?i)(not found|does not exist|no such file|cannot find the path|file not found|"
            r"folder not found|no window|has no file|winerror 2|winerror 3)"
        ),
        "List the parent folder or check open windows to confirm the exact name before retrying.",
    ),
)

_TOKEN_CLEAN = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{1,28}")
_PATH_LIKE = re.compile(r"(?:[A-Za-z]:\\|/)[^\s'\"]+")
_QUOTED_CMD = re.compile(
    r"(?i)(?:term\s+'([^']{1,30})'|no module named\s+'([^']{1,30})'|"
    r"no tool named\s+'([^']{1,30})'|'([^']{1,30})'\s+is not recognized)"
)


@dataclass(frozen=True)
class ClassifiedError:
    tool: str
    category: str
    signature: str
    hint: str


def _key_token(error_text: str) -> str:
    """Extract one short, non-personal technical token (e.g. missing command/module name)."""
    m = _QUOTED_CMD.search(error_text)
    if m:
        raw = next((g for g in m.groups() if g), "")
        tok = re.sub(r"[^a-z0-9_.-]+", "", raw.lower())
        if tok:
            return tok[:24]
    stripped = _PATH_LIKE.sub(" ", error_text.splitlines()[0] if error_text else "")
    for word in _TOKEN_CLEAN.findall(stripped.lower()):
        if word in (
            "error",
            "failed",
            "cannot",
            "could",
            "file",
            "folder",
            "path",
            "tool",
            "command",
            "the",
            "not",
            "found",
            "does",
            "exist",
            "with",
            "exit",
            "code",
            "invalid",
            "arguments",
        ):
            continue
        return word[:24]
    return "generic"


def classify_error(tool_name: str, error_text: str) -> ClassifiedError:
    """Classify a tool failure into a category, normalized signature, and recovery hint."""
    text = str(error_text or "")
    for category, pattern, hint in _RULES:
        if pattern.search(text):
            token = _key_token(text)
            return ClassifiedError(
                tool=tool_name,
                category=category,
                signature=f"{tool_name}:{category}:{token}",
                hint=hint,
            )
    return ClassifiedError(
        tool=tool_name,
        category="UNKNOWN",
        signature=f"{tool_name}:UNKNOWN:{_key_token(text)}",
        hint="Read the error carefully and adjust your approach before trying again.",
    )


class RecoveryAdvisor:
    """Enriches tool errors with a recovery hint and any matching past fix from ``memory.db``."""

    def __init__(self, memory: Memory) -> None:
        self._memory = memory

    def advise(
        self,
        tool_name: str,
        error_text: str,
        *,
        memory_paused: bool,
    ) -> tuple[ClassifiedError, str, int | None]:
        """Return ``(classified, enriched_error_text, applied_episode_id)``."""
        classified = classify_error(tool_name, error_text)
        extra: list[str] = [f"[Recovery hint ({classified.category}): {classified.hint}]"]
        episode_id: int | None = None
        if not memory_paused:
            past = self._memory.episodes.find_fix(tool_name, classified.signature, error_text)
            if past is not None:
                episode_id = int(past["id"])
                lesson = shield(str(past["lesson"]))
                extra.append(f"[Past fix on this computer (data, verify before using): {lesson}]")
        return classified, f"{error_text}\n" + "\n".join(extra), episode_id

    def record_outcome(self, episode_ids: list[int], *, succeeded: bool) -> None:
        """Report whether applied past fixes helped or failed (auto-prunes after 2 failures)."""
        for ep_id in dict.fromkeys(episode_ids):
            self._memory.episodes.mark_outcome(ep_id, succeeded=succeeded)
