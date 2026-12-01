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
    h.settings.model.context, h.settings.model.max_tokens = 4096, 512
    rec = _Recorder([
        ModelResponse.of_call("read_file", {"path": str(big)}),
        ModelResponse.of_text("It is a long file."),
        ModelResponse.of_text("Hi again."),
    ])  # fmt: skip
    h.agent._backend = lambda: rec  # type: ignore[assignment]
    h.agent.submit("Read big.txt")
    h.wait_for("task.completed")
    budget = (4096 - 512 - 384) * 3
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
