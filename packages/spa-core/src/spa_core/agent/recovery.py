"""Structured error classification, normalized signatures, and past-fix advisor (ADR-0046).

Turns raw tool failures into a small taxonomy with a one-line recovery hint and, when a matching
fix already worked on this computer, appends it as untrusted past data (zero cost on happy steps).
SPA's own tools say what kind a failure is; the patterns here read what came from elsewhere
(ADR-0075).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from spa_core.shared.text import shield
from spa_core.storage.memory import Memory
from spa_core.tools.base import (
    EffectUnknown,
    ErrorKind,
    Tool,
    ToolFailed,
    ToolText,
)

_RULES: tuple[tuple[ErrorKind, re.Pattern[str], str], ...] = (
    (
        "NEEDS_SELECTION",
        re.compile(
            r"(?i)^Stopped at .*?: (?:text is pending|a previous entry|typed .*?not confirmed)"
        ),
        "Choose the exact matching item once, then check the field. Do not retype pending text.",
    ),
    (
        "FORM_SCOPE",
        re.compile(
            r"(?i)^(?:Stopped at .*?: no field has this name|Control outside the active dialog)"
        ),
        "Check the active fields. Query the missing name. Keep the working form open.",
    ),
    (
        "STALE_STATE",
        re.compile(
            r"(?i)^(?:Missing required integer field (?:pid|window_id)|No window with window_id)"
        ),
        "Use computer__list_windows for the matching pid and window_id before reading.",
    ),
    (
        "VERIFICATION_FAILED",
        re.compile(
            r"(?i)^Stopped at .*?: (?:the window does not show|the field now holds|"
            r"the field could not be focused)"
        ),
        "Check the current value before making another change. Never submit until it is correct.",
    ),
    (
        "STALE_STATE",
        re.compile(r"(?i)^\[\d+\].*? is disabled, so nothing was pressed"),
        "Check for missing inputs or an active dialog. Do not press a disabled control again.",
    ),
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
        # Before the rules that read output: the limit is why it failed, whatever was printed.
        "EXTERNAL_RATE_OR_BLOCK",
        re.compile(r"(?i)\[stopped after \d+ seconds\]\s*$|^The script was stopped after \d+ "),
        "It ran past SPA's time limit. Do less in one run, or tell the user it takes longer.",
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
            r"absolute path|empty command|command is empty|invalid .*argument)"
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
            r"cannot access|only run inside your allowed folders|never runs commands as|"
            r"only reaches public websites|non-public address)"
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
            r"enoent.*(?:python|node|npm|pnpm|git|uv)|there is no tool named|could not find .*app|"
            r"no app called .* is installed|install python|powershell is not available)"
        ),
        (
            "Check what tools or commands are available (or use find_tools) "
            "before trying an alternative."
        ),
    ),
    (
        "EXTERNAL_RATE_OR_BLOCK",
        re.compile(
            r"(?i)(http(?: error)?\s*(?:401|403|429|50[0-4])|rate limit|too many requests|"
            r"timed out|timeout|did not answer|does not answer|"
            r"connection (?:refused|reset|aborted)|"
            r"actively refused|forcibly closed|getaddrinfo|urlopen error|"
            r"^error: cannot resolve \S+$|"  # SPA's own text; compilers say this of names
            r"net::err_(?:name_not_resolved|connection_\w+|internet_disconnected|timed_out|"
            r"address_unreachable|network_changed)|cannot search right now|captcha|"
            r"sign in required)"
        ),
        (
            "The external service rejected or timed out; "
            "try a different source or tell the user clearly."
        ),
    ),
    (
        # A missing web page: the generic hint below talks about folders and windows.
        "NOT_FOUND",
        re.compile(r"(?i)\bhttp(?: error)?\s*(?:404|410)\b"),
        "That page is not there. Use another result, or search for it.",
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
            r"folder not found|no window|has no file|winerror 2|winerror 3|"
            r"there is no (?:fact|tab)\b|no skill named|no file at\b)"
        ),
        "List the parent folder or check open windows to confirm the exact name before retrying.",
    ),
)

# A status that answers the request: the site is up, and asking it for something else may work.
_ANSWERED = re.compile(
    r"(?i)\bhttp(?: error)?\s*(?:401|403|404|410)\b|"
    r"\b(?:401 unauthorized|403 forbidden|404 not found|410 gone)\b"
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
    category: ErrorKind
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


def classify_error(
    tool_name: str, error_text: str, *, kind: ErrorKind | None = None
) -> ClassifiedError:
    """Classify a tool failure into a category, normalized signature, and recovery hint.

    A ``kind`` SPA set wins over the words. They then only pick among that kind's hints; if none
    fits, its last and most general one is used."""
    text = str(error_text or "")
    rules = _RULES if kind is None else tuple(rule for rule in _RULES if rule[0] == kind)
    found = next((rule for rule in rules if rule[1].search(text)), None)
    if found is None and kind is not None and rules:
        found = rules[-1]
    if found is None:
        category: ErrorKind = "UNKNOWN"
        hint = "Read the error carefully and adjust your approach before trying again."
    else:
        category, _, hint = found
    return ClassifiedError(
        tool=tool_name,
        category=category,
        signature=f"{tool_name}:{category}:{_key_token(text)}",
        hint=hint,
    )


def is_outage(category: str, error_text: str) -> bool:
    """Whether a failure says the endpoint itself is in trouble, so repeating it can pause the
    tool (ADR-0072). Being told no, or that there is no such page, does not."""
    if _ANSWERED.search(error_text):
        return False
    return category == "EXTERNAL_RATE_OR_BLOCK" or error_text.startswith(
        ("Error: Connection", "Error: Timeout")
    )


# ---- a second try (ADR-0075) -------------------------------------------------------------------
TRIED_TWICE = "[SPA tried this twice.]"


def may_read_again(tool: Tool, failure: ToolFailed) -> bool:
    """Only a read that SPA's own tool marked as safe to repeat. What may have happened is never
    done again, and a connected server's word never leads to a repeat."""
    return (
        failure.retry == "read"
        and not isinstance(failure, EffectUnknown)
        and not tool.server_identity
    )


def tried_twice(result: str, ok: bool) -> str:
    """``result`` saying that SPA ran the read twice: first on a success, so that cutting a long
    text keeps it, and last on a failure, whose first line the loop guards tell apart."""
    text = f"{TRIED_TWICE}\n{result}" if ok else f"{result}\n{TRIED_TWICE}"
    if not isinstance(result, ToolText):
        return text
    return ToolText(
        text,
        result.images,
        confirmed=result.confirmed,
        sent=result.sent,
        window=result.window,
        entered=result.entered,
    )


_ESCALATIONS: dict[str, str] = {
    "STALE_STATE": (
        "This UI target failed repeatedly. Switch strategy: read the window/page with a focused "
        "query, use fill or keyboard navigation, take a screenshot if vision is on, or call "
        "ask_user instead of retrying the same control."
    ),
    "COVERED": (
        "The control is still covered. Close the overlay/dialog first, switch to keyboard "
        "navigation, or ask the user for help."
    ),
    "FORM_SCOPE": (
        "The form scope mismatched repeatedly. Read the full active window/dialog, check its "
        "actual field names, or ask the user."
    ),
    "NOT_FOUND": (
        "The expected target was not found repeatedly. List the parent folder, open windows, "
        "or available tools to inspect real names, or ask the user."
    ),
    "VERIFICATION_FAILED": (
        "Verification failed repeatedly. Read the current state in full and change approach "
        "instead of repeating the same edit."
    ),
    "EXTERNAL_RATE_OR_BLOCK": (
        "The external service failed repeatedly. Switch to an alternative tool/source or report "
        "the outage to the user."
    ),
    "INVALID_ARGS": (
        "Arguments failed validation repeatedly. Check the tool's exact required parameter names "
        "and types before calling again."
    ),
}


class RecoveryAdvisor:
    """Enriches tool errors with a recovery hint, strategy escalation on repeats (ADR-0072),
    and any matching past fix from ``memory.db``."""

    def __init__(self, memory: Memory) -> None:
        self._memory = memory

    def advise(
        self,
        tool_name: str,
        error_text: str,
        *,
        memory_paused: bool,
        repeat_count: int = 1,
        kind: ErrorKind | None = None,
    ) -> tuple[ClassifiedError, str, int | None]:
        """Return ``(classified, enriched_error_text, applied_episode_id)``."""
        classified = classify_error(tool_name, error_text, kind=kind)
        extra: list[str] = [f"[Recovery hint ({classified.category}): {classified.hint}]"]
        if repeat_count >= 2:
            escalation = _ESCALATIONS.get(
                classified.category,
                "This approach failed repeatedly. Switch strategy or ask the user instead of "
                "retrying the same call.",
            )
            extra.append(f"[Strategy escalation: {escalation}]")
        episode_id: int | None = None
        if not memory_paused:
            episodes = self._memory.episodes
            past = episodes.find_fix(tool_name, classified.signature)
            if past is None:
                # A fix saved before this failure named its kind is filed under what its words give.
                by_words = classify_error(tool_name, error_text).signature
                past = episodes.find_fix(tool_name, by_words, error_text)
            if past is not None:
                episode_id = int(past["id"])
                lesson = shield(str(past["lesson"]))
                extra.append(f"[Past fix on this computer (data, verify before using): {lesson}]")
        return classified, f"{error_text}\n" + "\n".join(extra), episode_id

    def record_outcome(self, episode_ids: list[int], *, succeeded: bool) -> None:
        """Report whether applied past fixes helped or failed (auto-prunes after 2 failures)."""
        for ep_id in dict.fromkeys(episode_ids):
            self._memory.episodes.mark_outcome(ep_id, succeeded=succeeded)
