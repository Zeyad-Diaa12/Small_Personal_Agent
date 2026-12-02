"""Summarizing long chats (ADR-0028): the compaction point, turn boundaries, the controller."""

from __future__ import annotations

from spa_core.agent import compaction
from spa_core.config.settings import ModelSettings
from spa_model import Message, ModelResponse, ToolCall


def test_point_is_automatic_or_clamped_to_what_the_model_allows() -> None:
    auto = compaction.point(0, 16384, 1024)
    top = compaction.ceiling(16384, 1024)
    assert auto == int(top * compaction.SHARE)
    assert compaction.point(7000, 16384, 1024) == 7000
    assert compaction.point(100, 16384, 1024) == compaction.MIN_POINT
    assert compaction.point(10**6, 16384, 1024) == top
    assert compaction.point(0, 16384, 1024, tool_tokens=3000) < auto


def test_settings_clamp_the_compaction_point() -> None:
    assert ModelSettings().compact_at == 0
    assert ModelSettings(compact_at=500).compact_at == 2048
    assert (
        ModelSettings(context=8192, max_tokens=1024, compact_at=99999).compact_at
        == 8192 - 1024 - 384
    )
    assert ModelSettings(compact_at="nonsense").compact_at == 0  # type: ignore[arg-type]


def _turn(i: int) -> list[Message]:
    call = ToolCall("read_file", {"path": f"f{i}"}, None, f"c{i}")
    return [
        Message("user", f"question {i}"),
        Message("assistant", "", tool_calls=(call,)),
        Message("tool", "x" * 50, tool_call_id=f"c{i}"),
        Message("assistant", f"answer {i}"),
    ]


def test_turns_are_split_where_a_user_message_starts() -> None:
    history = _turn(1) + _turn(2) + _turn(3)
    older, recent = compaction.split_turns(history, 2)
    assert older == _turn(1) and recent == _turn(2) + _turn(3)
    assert compaction.split_turns(_turn(1), 2) == ([], _turn(1))
    assert compaction.split_turns(history, 0) == (history, [])


def test_summary_round_trips_through_the_saved_history() -> None:
    saved = compaction.join_summary("- likes tea", _turn(1))
    assert saved[0].role == "system"
    assert compaction.split_summary(saved) == ("- likes tea", _turn(1))
    assert compaction.split_summary(_turn(1)) == ("", _turn(1))
    assert compaction.join_summary("", _turn(1)) == _turn(1)


def test_transcript_cuts_tool_results_and_keeps_the_newest() -> None:
    long = [Message("user", "hi"), Message("tool", "y" * 5000, tool_call_id="c")]
    text = compaction.transcript(long, 10_000)
    assert "User: hi" in text and len(text) < 600
    text = compaction.transcript(_turn(1) * 50, 300)
    assert text.startswith("[the oldest part is left out]") and text.endswith("answer 1")


def _long_history() -> list[Message]:
    history: list[Message] = []
    for i in range(6):
        history += [Message("user", f"step {i} " + "word " * 400), Message("assistant", "ok")]
    return history


def test_a_long_chat_is_summarized_and_saved(harness) -> None:
    def respond(messages, tools):
        if messages[0].content == compaction.SUMMARIZER:
            return ModelResponse.of_text("- The user is planning a trip.")
        assert compaction.SUMMARY_HEAD in messages[0].content  # folded into the system prompt
        return ModelResponse.of_text("Done.")

    h = harness(respond)
    h.settings.model.context, h.settings.model.compact_at = 8192, 2048
    h.agent.load_history(_long_history())
    saved: list[list[Message]] = []
    h.agent._on_history = saved.append  # the chat store's hook
    h.agent.submit("and now?")
    h.wait_for("task.completed")
    event = h.wait_for("agent.compacted")
    assert event["summary"] == "- The user is planning a trip."
    assert event["tokens_after"] < event["tokens_before"]
    head, *rest = saved[-1]
    assert head.role == "system" and "planning a trip" in head.content
    assert [m.content for m in rest if m.role == "user"][-1] == "and now?"
    assert len([m for m in rest if m.role == "user"]) <= compaction.KEEP_TURNS + 1


def test_a_failed_summary_falls_back_to_dropping_old_turns(harness) -> None:
    def respond(messages, tools):
        if messages[0].content == compaction.SUMMARIZER:
            return ModelResponse.of_text("")
        return ModelResponse.of_text("Done.")

    h = harness(respond)
    h.settings.model.context, h.settings.model.compact_at = 8192, 2048
    h.agent.load_history(_long_history())
    h.agent.submit("and now?")
    assert h.wait_for("task.completed")["answer"] == "Done."
    assert "agent.compacted" not in h.methods()
    assert any(e["kind"] == "compaction_failed" for e in h.audit.tail())


def test_a_chat_with_many_messages_is_summarized_and_capped_in_one_go(harness) -> None:
    from spa_core.agent import controller
    from spa_core.agent.controller import COMPACT_MESSAGES, HISTORY_KEEP, HISTORY_MESSAGES

    assert HISTORY_KEEP < HISTORY_MESSAGES and COMPACT_MESSAGES <= HISTORY_KEEP
    calls: list[int] = []

    def script(messages, specs) -> ModelResponse:
        calls.append(len(messages))
        if messages[0].content.startswith(compaction.SUMMARIZER[:30]):
            raise RuntimeError("summarizer down")  # falls back to the cap
        return ModelResponse.of_text("ok")

    h = harness(script)
    short = []
    for i in range(HISTORY_MESSAGES // 2):
        short += [Message("user", f"q{i}"), Message("assistant", f"a{i}")]
    h.agent.load_history(short)
    h.agent.submit("one more")
    h.wait_for("task.completed")
    kept = h.agent._history
    assert len(kept) <= HISTORY_KEEP and kept[0].role == "user"
    assert kept[-1].content == "ok"
    assert any(e["kind"] == "compaction_failed" for e in h.audit.tail())
    assert controller.HISTORY_MESSAGES == HISTORY_MESSAGES
