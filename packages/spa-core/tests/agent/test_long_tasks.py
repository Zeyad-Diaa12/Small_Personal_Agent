"""Long tasks and big input never run out of room (ADR-0037)."""

from __future__ import annotations

import json
from typing import Any

from spa_core.agent import pieces
from spa_core.agent.context import EARLIER, FOLDED, fold, request_size, task_steps
from spa_core.tools.base import tool
from spa_model import Message, ModelResponse, ToolCall

CONTEXT, MAX_TOKENS = 8192, 1024
BUDGET = (CONTEXT - MAX_TOKENS - 384) * 3  # characters a request may hold at the start


def _size(messages, tools) -> int:
    return sum(len(m.content) for m in messages) + len(json.dumps([t.to_mcp() for t in tools]))


def _paired(messages: list[Message]) -> bool:
    """Every tool result follows the call that produced it (what chat templates need)."""
    open_calls: set[str] = set()
    for m in messages:
        if m.role == "assistant":
            open_calls = {c.id for c in m.tool_calls if c.id}
        elif m.role == "tool" and m.tool_call_id not in open_calls:
            return False
    return True


def _reading_tool() -> Any:
    return tool(
        "read_sensor", "Read a sensor log.",
        {"type": "object", "properties": {"n": {"type": "integer"}}},
        risk="read_only", run=lambda a: f"Sensor {a.get('n')}: " + "reading ok; " * 170,
    )  # fmt: skip


def _setup(h, steps: int) -> None:
    h.settings.model.context, h.settings.model.max_tokens = CONTEXT, MAX_TOKENS
    h.settings.max_steps = steps + 5


def test_a_40_step_task_on_an_8k_context_finishes(harness) -> None:
    sent: list[int] = []
    seen: list[list[Message]] = []

    def model(messages, tools):
        sent.append(_size(messages, tools))
        seen.append(list(messages))
        n = sum(1 for m in messages if m.role == "assistant" and m.tool_calls)
        n += messages[1].content.count("\n- read_sensor(") if len(messages) > 1 else 0
        n += sum(m.content.count("\n- read_sensor(") for m in messages if m.role == "user")
        if len(sent) <= 40:
            return ModelResponse(
                text="",
                tool_calls=(ToolCall("read_sensor", {"n": len(sent)}, None, f"c{len(sent)}"),),
            )
        return ModelResponse.of_text("All 40 sensors read.")

    h = harness(model, extra=[_reading_tool()])
    _setup(h, 40)
    h.agent.submit("Read sensors 1 to 40 and tell me when you're done.")
    done = h.wait_for("task.completed", timeout=20)
    assert done["answer"] == "All 40 sensors read."
    assert max(sent) <= BUDGET * 1.05  # every request fit (the estimate is corrected on the way)
    assert all(_paired(m) for m in seen)
    assert "agent.folded" in h.methods()
    last = seen[-1]
    assert (
        EARLIER in last[1].content
        or EARLIER in last[0].content
        or any(EARLIER in m.content for m in last if m.role == "user")
    )
    # The newest steps are still word for word.
    assert last[-1].role == "tool" and FOLDED not in last[-1].content
    # The folded lines stay in the saved history, so the next task knows what was done.
    user = next(m for m in h.agent._history if m.role == "user")
    assert EARLIER in user.content and user.content.startswith("Read sensors 1 to 40")


def test_a_60000_character_paste_is_read_in_pieces(harness) -> None:
    paste = "".join(f"Line {i}: the quick brown fox. " for i in range(2000))
    assert len(paste) > 60_000
    seen: list[tuple[list[Message], list[str]]] = []

    def model(messages, tools):
        seen.append((list(messages), [t.name for t in tools]))
        if len(seen) == 1:
            note = messages[-1].content
            start = int(note.split("start=")[1].split(")")[0])
            call = ToolCall(pieces.NAME, {"ref": 1, "start": start}, None, "r1")
            return ModelResponse(text="", tool_calls=(call,))
        return ModelResponse.of_text("It is a list of lines about a fox.")

    h = harness(model)
    _setup(h, 5)
    h.agent.submit(paste)
    assert h.wait_for("task.completed")["answer"].startswith("It is a list")
    first, names = seen[0]
    size = int(first[-1].content.split("start=")[1].split(")")[0])
    assert 0 < size < pieces.piece_size(BUDGET)  # the room next to the prompt and tools
    assert (
        first[-1].content.startswith("Line 0:")
        and len(first[-1].content) < pieces.piece_size(BUDGET) + 600
    )
    assert first[-1].content.endswith(paste.strip()[-200:])  # the end of a paste is shown too
    assert "read_more(ref=1, start=" in first[-1].content and pieces.NAME in names
    second = seen[1][0][-1].content
    assert second.startswith(paste[size : size + 20]) and "[Text 1:" in second
    # The chat keeps the first piece and the note, not 60,000 characters.
    saved = next(m for m in h.agent._history if m.role == "user")
    assert len(saved.content) < pieces.piece_size(BUDGET) + 600


def test_a_huge_tool_result_is_kept_aside_too(harness) -> None:
    page = tool("fetch_page", "A page.", {"type": "object", "properties": {}}, risk="read_only",
                run=lambda a: "word " * 20_000)  # fmt: skip
    seen: list[str] = []

    def model(messages, tools):
        seen.append(messages[-1].content)
        if len(seen) == 1:
            return ModelResponse(text="", tool_calls=(ToolCall("fetch_page", {}, None, "p"),))
        return ModelResponse.of_text("ok")

    h = harness(model, extra=[page])
    _setup(h, 5)
    h.agent.submit("Read the page")
    h.wait_for("task.completed")
    assert "read_more(ref=1, start=" in seen[1] and len(seen[1]) < pieces.MAX_PIECE + 400


def test_the_context_meter_reports_every_call_and_the_open_chat(harness) -> None:
    h = harness([ModelResponse.of_text("Hi!")])
    h.agent.load_history([Message("user", "x" * 3000), Message("assistant", "ok")])
    opened = [p for m, p in h.events if m == "context.usage"][-1]
    assert opened["estimated"] and opened["tokens"] > 0 and opened["window"] == 16384
    h.agent.submit("hello")
    h.wait_for("task.completed")
    used = [p for m, p in h.events if m == "context.usage"][-1]
    assert not used["estimated"] and 0 < used["point"] < used["window"]
    assert h.agent.snapshot()["context"] == used


# ---- fold() itself ---------------------------------------------------------------------------
def _turn(n: int, skill_first: bool = False) -> list[Message]:
    turn = [Message("user", "Do the thing")]
    for i in range(n):
        name = "use_skill" if skill_first and i == 0 else "read_sensor"
        call = ToolCall(name, {"n": i}, None, f"c{i}")
        body = '<skill name="notes">Use bullets.</skill>' if name == "use_skill" else f"r{i} " * 400
        turn += [
            Message("assistant", "", tool_calls=(call,)),
            Message("tool", body, tool_call_id=f"c{i}"),
        ]
    return turn


def test_fold_digests_first_then_merges_whole_steps() -> None:
    system = Message("system", "S")
    turn = _turn(10)
    full = request_size(system, [], turn, [])
    assert fold(system, [], turn, [], int(full * 0.7)) > 0
    assert len(task_steps(turn)) == 10 and FOLDED in turn[2].content  # digests were enough
    assert turn[-1].content == "r9 " * 400

    turn = _turn(10)
    assert fold(system, [], turn, [], 1500) > 0
    assert len(task_steps(turn)) < 10 and EARLIER in turn[0].content
    assert "- read_sensor(n=0): r0 r0" in turn[0].content
    assert _paired(turn)


def test_a_folded_step_keeps_the_end_of_its_result() -> None:
    """A warning or a status usually comes last; the real model missed one when digests kept
    only the start (2026-12-04)."""
    system = Message("system", "S")
    turn = [Message("user", "Check the sensors")]
    for i in range(6):
        call = ToolCall("read_sensor", {"n": i}, None, f"c{i}")
        body = "temperature 21.4 C; " * 40 + ("WARNING: fan stalled." if i == 1 else "status ok.")
        turn.append(Message("assistant", "", tool_calls=(call,)))
        turn.append(Message("tool", body, tool_call_id=f"c{i}"))
    fold(system, [], turn, [], int(request_size(system, [], turn, []) * 0.8))
    warned = next(m for m in turn if m.tool_call_id == "c1")
    assert "WARNING: fan stalled." in warned.content and FOLDED in warned.content
    fold(system, [], turn, [], 900)
    assert "read_sensor(n=1): " in turn[0].content
    assert "WARNING: fan stalled." in turn[0].content


def test_fold_never_touches_a_loaded_skill() -> None:
    system = Message("system", "S")
    turn = _turn(8, skill_first=True)
    fold(system, [], turn, [], 600)
    assert turn[1].tool_calls[0].name == "use_skill"
    assert turn[2].content == '<skill name="notes">Use bullets.</skill>'
    assert _paired(turn)


def test_pieces_drop_the_oldest_and_say_when_gone() -> None:
    p = pieces.Pieces()
    for i in range(pieces.MAX_KEPT + 2):
        p.shorten(str(i) * 5000, 2000)
    assert p.read(pieces.MAX_KEPT + 2, 2000, 2000).startswith(str(pieces.MAX_KEPT + 1))
    try:
        p.read(1, 0, 2000)
    except Exception as exc:
        assert "no longer available" in str(exc)
    p.clear()
    assert not p


def test_read_more_jumps_to_a_word() -> None:
    p = pieces.Pieces()
    text = "".join(f"Entry {i}: nothing to report. " for i in range(3000))
    text = text.replace("Entry 2500: nothing", "Entry 2500: the spare key is in the blue box")
    p.shorten(text, 3000, with_end=True)
    found = p.read(1, 0, 3000, find="Spare Key")
    assert "the spare key is in the blue box" in found and "[Text 1:" in found
    assert "no 'parrot'" in p.read(1, 0, 3000, find="parrot")


def test_the_earlier_steps_lines_stay_small() -> None:
    system = Message("system", "S")
    turn = [Message("user", "Check")]
    for i in range(60):
        call = ToolCall("read_sensor", {"n": i}, None, f"c{i}")
        body = "temperature 21.4 C; " * 40 + ("WARNING: fan stalled." if i == 50 else "ok.")
        turn.append(Message("assistant", "", tool_calls=(call,)))
        turn.append(Message("tool", body, tool_call_id=f"c{i}"))
    fold(system, [], turn, [], 6000)
    lines = turn[0].content.partition(EARLIER)[2]
    assert len(lines) <= 6000 // 4 + 200
    assert "earlier steps: read_sensor x" in lines  # the oldest are counted
    assert "WARNING: fan stalled." in "".join(m.content for m in turn)  # a digest keeps its end

    turn = [Message("user", "Check")]
    for i in range(60):
        call = ToolCall("read_sensor", {"n": i}, None, f"c{i}")
        body = "temperature 21.4 C; " * 40 + ("WARNING: fan stalled." if i == 3 else "ok.")
        turn.append(Message("assistant", "", tool_calls=(call,)))
        turn.append(Message("tool", body, tool_call_id=f"c{i}"))
    fold(system, [], turn, [], 6000)
    lines = turn[0].content.partition(EARLIER)[2]
    assert "read_sensor(n=3)" in lines and "WARNING: fan stalled." in lines  # kept longest
    assert request_size(system, [], turn, []) <= 6000 and _paired(turn)


def test_a_paste_without_line_breaks_stays_one_piece_at_any_size() -> None:
    """CI on Linux (2026-12-04): a slightly different piece size cut the end mid-number, the
    fragment matched a line far back, and with no line break the part stretched over 20,000
    characters, so the request could not fit."""
    paste = "".join(f"Line {i}: the quick brown fox. " for i in range(2000))
    for size in range(2000, 12_001, 7):
        shown = pieces.Pieces().shorten(paste, size, with_end=True)
        assert len(shown) < size + 600, size


def test_a_pasted_text_shows_the_parts_that_match_its_question() -> None:
    lines = [f"Entry {i}: routine maintenance log, nothing unusual today." for i in range(900)]
    lines[850] = "Entry 850: the spare key for the storage room is kept in the blue toolbox."
    text = (
        "\n".join(lines) + "\n\nIn the log above, where is the spare key for the storage room kept?"
    )
    shown = pieces.Pieces().shorten(text, 3600, with_end=True)
    assert "blue toolbox" in shown and "which match your words" in shown
    assert shown.endswith("where is the spare key for the storage room kept?")
    assert len(shown) < 3600 + 600
