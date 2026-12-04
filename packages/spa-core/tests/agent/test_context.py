"""Staying inside the model's context window."""

from __future__ import annotations

import json
from pathlib import Path

from spa_model import ModelResponse


class _Recorder:
    """A backend that records the size of every request; optionally overflows once."""

    def __init__(self, replies: list[ModelResponse], overflow_first: bool = False) -> None:
        self.replies = replies
        self.sizes: list[int] = []
        self.overflow = overflow_first

    def generate(self, messages, tools, config):
        from spa_model import BackendError

        size = sum(len(m.content) for m in messages) + len(json.dumps([t.to_mcp() for t in tools]))
        self.sizes.append(size)
        if self.overflow:
            self.overflow = False
            raise BackendError(
                'HTTP 400 from model server: {"error":{"code":400,"message":"request (9000 '
                'tokens) exceeds the available context size (8192 tokens), try increasing it",'
                f'"type":"exceed_context_size_error","n_prompt_tokens":{size // 2},"n_ctx":8192}}}}'
            )
        return self.replies.pop(0)


def test_large_tool_results_are_cut_to_fit_and_kept_short_in_history(
    harness, tmp_path: Path
) -> None:
    (tmp_path / "ok").mkdir()
    big = tmp_path / "ok" / "big.txt"
    big.write_text("word " * 6000)
    h = harness([])
    # 6k tokens: the tool definitions alone take most of a 4k request since ADR-0036/0037.
    h.settings.model.context, h.settings.model.max_tokens = 6144, 512
    rec = _Recorder([
        ModelResponse.of_call("read_file", {"path": str(big)}),
        ModelResponse.of_text("It is a long file."),
        ModelResponse.of_text("Hi again."),
    ])  # fmt: skip
    h.agent._backend = lambda: rec  # type: ignore[assignment]
    h.agent.submit("Read big.txt")
    h.wait_for("task.completed")
    budget = (6144 - 512 - 384) * 3
    assert max(rec.sizes) <= budget
    tool_msgs = [m for m in h.agent._history if m.role == "tool"]
    assert tool_msgs and all(len(m.content) < 800 for m in tool_msgs)
    h.events.clear()
    h.agent.submit("Hello")
    assert h.wait_for("task.completed")["answer"] == "Hi again."


def test_context_overflow_is_retried_smaller_once(harness, tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    big = tmp_path / "ok" / "big.txt"
    big.write_text("lorem ipsum " * 900)
    h = harness([])
    rec = _Recorder(
        [ModelResponse.of_call("read_file", {"path": str(big)}), ModelResponse.of_text("Done.")]
    )
    h.agent._backend = lambda: rec  # type: ignore[assignment]
    h.agent.submit("Read it")
    assert h.wait_for("task.completed")["answer"] == "Done."
    rec2 = _Recorder([ModelResponse.of_text("x")], overflow_first=True)
    rec2.overflow = True
    h.events.clear()
    h.agent._backend = lambda: rec2  # type: ignore[assignment]
    h.agent.submit("Again")
    h.wait_for("task.completed")
    assert len(rec2.sizes) == 2 and rec2.sizes[1] <= rec2.sizes[0]


def test_the_start_of_every_request_stays_the_same_across_a_chat(harness) -> None:
    """llama-server reuses what it already read only while the start of the request is
    unchanged (measured 2026-12-02): the system prompt and tools must not change per task,
    and the saved notes go with the task's own message, not into the system prompt."""
    import re

    from spa_core.agent.prompt import SYSTEM_PROMPT

    sent: list[tuple[list, list]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append((list(messages), [s.name for s in specs]))
        return ModelResponse.of_text("ok")

    h = harness(script)
    h.memory.remember("The user's garden is in the back yard.")
    h.memory.remember("The user's cat is called Miso.")
    h.agent.submit("tell me about the garden")
    h.wait_for("task.completed")
    h.events.clear()
    h.agent.submit("and the cat?")
    h.wait_for("task.completed")
    (first, tools1), (second, tools2) = sent
    assert first[0] == second[0] and tools1 == tools2  # same system prompt and tool list
    assert "garden is in the back yard" not in first[0].content
    assert "<notes>" in first[1].content and "garden" in first[1].content
    assert "<notes>" in second[-1].content and "Miso" in second[-1].content
    # The history (what the next task sees, and what is saved) keeps the plain message.
    assert second[1].content == "tell me about the garden"
    assert all("<notes>" not in m.content for m in h.agent._history)
    assert "{today}" in SYSTEM_PROMPT and not re.search(r"\d{1,2}:\d{2}", first[0].content)


def test_old_history_is_dropped_well_below_the_limit(tmp_path: Path) -> None:
    """One larger drop instead of one small drop per step (each drop shifts the start)."""
    from spa_core.agent.context import DROP_TO, fit, request_size
    from spa_model import Message

    system = Message("system", "s" * 100)
    history = []
    for i in range(20):
        history += [Message("user", f"q{i} " + "x" * 300), Message("assistant", "a" * 300)]
    turn = [Message("user", "now")]
    budget = request_size(system, history, turn, []) - 50
    assert fit(system, history, turn, [], budget)
    assert request_size(system, history, turn, []) <= budget * DROP_TO
    assert history[0].role == "user"


def test_image_requests_do_not_skew_the_token_estimate(harness) -> None:
    from spa_core.agent.context import CHARS_PER_TOKEN
    from spa_model import Image, Message, Usage

    def script(messages, specs) -> ModelResponse:
        return ModelResponse(text="ok", usage=Usage(prompt_tokens=10))

    h = harness(script)
    h.agent._history = [
        Message("user", "look"), Message("user", "[shot]", images=(Image("image/png", b"x"),)),
    ]  # fmt: skip
    h.agent.submit("hi")
    h.wait_for("task.completed")
    assert h.agent._budget.chars_per_token == CHARS_PER_TOKEN


def test_impossible_budget_stops_after_minimum_tool_text():
    from concurrent.futures import Future
    from threading import Thread

    from spa_core.agent.context import fit
    from spa_model import Message

    done = Future()
    Thread(
        target=lambda: done.set_result(
            fit(Message("system", "s" * 5000), [], [Message("tool", "t" * 800)], [], 2000)
        ),
        daemon=True,
    ).start()
    assert done.result(timeout=2) is False
