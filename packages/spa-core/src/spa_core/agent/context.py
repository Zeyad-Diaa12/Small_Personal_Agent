"""Keeping each model request inside the context window (no behaviour of its own: pure helpers).

Before every call, old history is dropped a whole turn at a time, then the largest tool results
of the running task are clipped. On an overflow the server's own token count corrects the
characters-per-token estimate, so the retry fits.
"""

from __future__ import annotations

import json
import re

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


def clip_message(m: Message, limit: int) -> Message:
    if m.role != "tool" or len(m.content) <= limit:
        return m
    cut = len(m.content) - limit
    text = f"{m.content[:limit]}\n... [{cut} more characters left out to fit the model's memory]"
    return Message(m.role, text, m.tool_calls, m.tool_call_id)


def whole_turns(messages: list[Message]) -> list[Message]:
    """Drop leading messages until the list starts at a user message, so no tool result is
    left without the call that produced it."""
    while messages and messages[0].role != "user":
        messages = messages[1:]
    return messages


def fit(
    system: Message,
    history: list[Message],
    turn: list[Message],
    specs: list[ToolSpec],
    budget: int,
) -> bool:
    """Trim in place until the request fits ``budget`` characters: first the oldest history,
    a whole turn at a time (down to ``DROP_TO`` of the budget), then the largest tool results
    of this task. False if it cannot."""
    if history and request_size(system, history, turn, specs) > budget:
        while history and request_size(system, history, turn, specs) > budget * DROP_TO:
            del history[0]
            history[:] = whole_turns(history)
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
