"""Keeping each model request inside the context window (no behaviour of its own: pure helpers).

Before every call, old history is dropped a whole turn at a time, then the largest tool results
of the running task are clipped. On an overflow the server's own token count corrects the
characters-per-token estimate, so the retry fits.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from spa_model import Message, ToolSpec

# Context budget (tokens): room kept free on top of the answer's max_tokens, for the chat
# template's own tokens.
RESERVE_TOKENS = 384
MIN_TOOL_CHARS = 400
# When old history must go, drop it until the request is this share of the budget, not just
# under it: every drop changes the start of the request (the server reads it all again), so one
# larger drop beats one small drop on every step.
DROP_TO = 0.8
# Starting estimate of characters per token; corrected from the server's count on overflow.
CHARS_PER_TOKEN = 3.0


class ContextBudget:
    """The size estimate for one agent: characters per token, corrected on overflow."""

    def __init__(self) -> None:
        self.chars_per_token = CHARS_PER_TOKEN

    def chars(self, n_ctx: int, max_tokens: int) -> int:
        """How many characters a request may have, leaving room for the answer."""
        return int((n_ctx - max_tokens - RESERVE_TOKENS) * self.chars_per_token)

    def correct(self, sent_chars: int, n_prompt: int) -> None:
        """Learn from an overflow: ``sent_chars`` were ``n_prompt`` tokens. Only ever lowers
        the estimate, so the retry is sure to fit."""
        measured = sent_chars / max(n_prompt, 1)
        self.chars_per_token = max(1.0, min(self.chars_per_token, measured))

    def observe(self, sent_chars: int, n_prompt: int) -> None:
        """Learn from a normal reply's token count, so sizes in tokens stay close to exact."""
        if n_prompt > 0:
            self.chars_per_token = max(1.0, sent_chars / n_prompt)

    def tokens(self, chars: int) -> int:
        return int(chars / self.chars_per_token)


# What one screenshot costs, in tokens, before the server's count corrects the estimate.
# Measured 2026-12-02 with Qwen 3.5 4B: 800x600 took 491 tokens, 1280x720 took 896.
IMAGE_TOKENS = 1000


def message_size(m: Message) -> int:
    calls = sum(
        len(c.name) + len(c.raw_arguments or json.dumps(c.arguments or {})) for c in m.tool_calls
    )
    images = int(len(m.images) * IMAGE_TOKENS * CHARS_PER_TOKEN)
    return len(m.content) + calls + images + 12


def request_size(
    system: Message, history: list[Message], turn: list[Message], specs: list[ToolSpec]
) -> int:
    tools = len(json.dumps([t.to_mcp() for t in specs], ensure_ascii=False))
    return tools + sum(message_size(m) for m in (system, *history, *turn))


def clip_message(m: Message, limit: int, at: Callable[[str, int], int] | None = None) -> Message:
    """A tool result cut to ``limit`` characters. A closing note in brackets (how to read on,
    ADR-0037) is kept, so the model still knows where the rest is. ``at`` may move the cut
    earlier, so that what is kept never ends inside a key."""
    if m.role != "tool" or len(m.content) <= limit:
        return m
    body, _, last = m.content.rpartition("\n")
    note = f"\n{last}" if body and last.startswith("[") and len(last) <= 300 else ""
    content = body if note else m.content
    end = limit if at is None else at(content, limit)
    left = len(content) - end
    text = f"{content[:end]}\n... [{left} more characters left out to fit the model's memory]"
    return Message(m.role, text + note, m.tool_calls, m.tool_call_id)


def whole_turns(messages: list[Message]) -> list[Message]:
    """Drop leading messages until the list starts at a user message, so no tool result is
    left without the call that produced it."""
    while messages and messages[0].role != "user":
        messages = messages[1:]
    return messages


# ---- folding the running task (ADR-0037) ------------------------------------------------------
KEEP_STEPS = 2  # the newest steps stay word for word
DIGEST_CHARS = 200  # what a folded result keeps
LINE_CHARS = 140  # what a step keeps once it is a line under "Earlier steps"
FOLD_FROM = 0.9  # a running task is folded once it fills this share of its room...
FOLD_TO = 0.6  # ...down to this share, so folds happen rarely
FOLDED = "[folded to save room]"
EARLIER = "\n\n[Earlier steps of this task, folded to save room:]"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _skill(m: Message) -> bool:
    return m.role == "tool" and m.content.startswith("<skill name=")


def task_steps(turn: list[Message]) -> list[tuple[int, int]]:
    """[start, end) of each step after the user's message: a tool call with its results (and
    the screenshot shown with them)."""
    starts = [i for i, m in enumerate(turn) if i > 0 and m.role == "assistant" and m.tool_calls]
    return [(s, starts[k + 1] if k + 1 < len(starts) else len(turn)) for k, s in enumerate(starts)]


def _digest(text: str, limit: int) -> str:
    """The start and the end of a result: a status or a warning often comes last."""
    flat = _flat(text)
    if len(flat) <= limit:
        return flat
    tail = limit * 2 // 5
    return f"{flat[: limit - tail]} … {flat[-tail:]} {FOLDED}"


def _line(turn: list[Message], start: int, end: int) -> str:
    """One line for a step: each call with its arguments and the start of its result."""
    results = {m.tool_call_id: m.content for m in turn[start:end] if m.role == "tool"}
    parts = []
    for c in turn[start].tool_calls:
        args = ", ".join(f"{k}={_flat(str(v))[:40]}" for k, v in (c.arguments or {}).items())
        result = _digest(results.get(c.id, "").replace(FOLDED, ""), LINE_CHARS)
        parts.append(f"{c.name}({args}): {result.replace(FOLDED, '').strip()}")
    return "- " + "; ".join(parts)


def fold(
    system: Message,
    history: list[Message],
    turn: list[Message],
    specs: list[ToolSpec],
    target: int,
    keep: int = KEEP_STEPS,
) -> int:
    """Fold older steps of the running task in place until the request is at most ``target``
    characters: first their results become digests, then the oldest steps become one line each
    at the end of the user's message (newest ``keep`` steps stay; down to one if need be).
    A loaded skill is never folded. Returns how many steps were folded."""
    if request_size(system, history, turn, specs) <= target:
        return 0
    digested = 0
    for start, end in task_steps(turn)[:-keep]:
        changed = False
        for i in range(start + 1, end):
            m = turn[i]
            if m.role == "tool" and not _skill(m) and len(m.content) > DIGEST_CHARS + 40:
                turn[i] = Message(
                    "tool", _digest(m.content, DIGEST_CHARS), tool_call_id=m.tool_call_id
                )
                changed = True
        digested += changed
        if request_size(system, history, turn, specs) <= target:
            return digested
    merged = 0
    for keep_now in (keep, 1):
        while request_size(system, history, turn, specs) > target:
            steps = [(s, e) for s, e in task_steps(turn)[:-keep_now] if not _skill(turn[s + 1])]
            if not steps:
                break
            start, end = steps[0]
            was_digested = any(FOLDED in m.content for m in turn[start + 1 : end])
            line = _line(turn, start, end)
            head = turn[0].content
            note = head if EARLIER in head else head + EARLIER
            note = _cap_lines(f"{note}\n{line}", max(MIN_LINES_CHARS, target // 4))
            turn[0] = Message("user", note, images=turn[0].images)
            del turn[start:end]
            merged += 1
            digested -= was_digested
    return digested + merged


MIN_LINES_CHARS = 1200  # the "Earlier steps" lines may always hold this much
SHORT_LINE = 70  # an older line, once the lines grow past their share
_COUNTED = re.compile(r"^- \((\d+) earlier steps: (.*)\)$")
_CALLS = re.compile(r"(?:^- |; )([\w.-]+)\(")
# A line that reports a problem is kept longest: it is what a summary of the work needs.
_ALERT = re.compile(
    r"(?i)\b(error|warning|warn|fail(ed|ure)?|denied|refused|blocked|not found|missing|"
    r"exception|invalid|rejected)\b"
)


def _cap_lines(text: str, limit: int) -> str:
    """Keep the "Earlier steps" lines within ``limit`` characters: the oldest lines first keep
    only their start and end, then the oldest collapse into one line that counts them. Lines
    that report a problem collapse last."""
    head, _, body = text.partition(EARLIER)
    lines = body.strip("\n").split("\n")
    counted = _COUNTED.match(lines[0])
    kinds: dict[str, int] = {}
    n = 0
    if counted:
        lines = lines[1:]
        n = int(counted.group(1))
        for item in counted.group(2).split(", "):
            name, _, times = item.partition(" x")
            kinds[name] = kinds.get(name, 0) + int(times or 1)

    def size() -> int:
        return sum(len(x) + 1 for x in lines) + (60 + 30 * len(kinds) if n else 0)

    for i, line in enumerate(lines):
        if size() <= limit:
            break
        if len(line) > SHORT_LINE + 20:
            lines[i] = "- " + _digest(line[2:], SHORT_LINE).replace(f" {FOLDED}", "")
    while size() > limit and len(lines) > 1:
        plain = [i for i, x in enumerate(lines[:-1]) if not _ALERT.search(x)]
        i = plain[0] if plain else 0
        for name in _CALLS.findall(lines.pop(i)):
            kinds[name] = kinds.get(name, 0) + 1
        n += 1
    if n:
        listed = ", ".join(k if c == 1 else f"{k} x{c}" for k, c in kinds.items())
        lines.insert(0, f"- ({n} earlier steps: {listed})")
    return f"{head}{EARLIER}\n" + "\n".join(lines)


def fit(
    system: Message,
    history: list[Message],
    turn: list[Message],
    specs: list[ToolSpec],
    budget: int,
) -> bool:
    """Trim in place until the request fits ``budget`` characters: first the oldest history,
    a whole turn at a time (down to ``DROP_TO`` of the budget), then older steps of this task
    are folded (ADR-0037), then the largest tool results are clipped. False if it cannot."""
    if history and request_size(system, history, turn, specs) > budget:
        while history and request_size(system, history, turn, specs) > budget * DROP_TO:
            del history[0]
            history[:] = whole_turns(history)
    if request_size(system, history, turn, specs) > budget:
        fold(system, history, turn, specs, int(budget * DROP_TO))
    candidates = sorted(
        (i for i, m in enumerate(turn) if m.role == "tool" and len(m.content) > MIN_TOOL_CHARS),
        key=lambda i: len(turn[i].content),
        reverse=True,
    )
    size = request_size(system, history, turn, specs)
    for i in candidates:
        if size <= budget:
            break
        old = turn[i]
        clipped = clip_message(old, max(MIN_TOOL_CHARS, len(old.content) - (size - budget) - 200))
        if len(clipped.content) < len(old.content):
            turn[i] = clipped
            size -= len(old.content) - len(clipped.content)
    return size <= budget


def parse_overflow(error: str) -> tuple[int, int] | None:
    """(prompt tokens, context size) from llama-server's context-overflow error, else None."""
    if "exceed_context_size" not in error and "exceeds the available context" not in error:
        return None
    prompt = re.search(r'"n_prompt_tokens"\s*:\s*(\d+)', error) or re.search(
        r"request \((\d+) tokens", error
    )
    ctx = re.search(r'"n_ctx"\s*:\s*(\d+)', error) or re.search(
        r"context size \((\d+) tokens", error
    )
    if not prompt or not ctx:
        return None
    return int(prompt.group(1)), int(ctx.group(1))
