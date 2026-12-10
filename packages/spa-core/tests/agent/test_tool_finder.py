"""Deferred tools, find_tools and superseded window reads (ADR-0029)."""

from __future__ import annotations

from typing import Any

from spa_core.agent.controller import SUPERSEDED
from spa_core.agent.tool_finder import tool_finder
from spa_core.tools.base import Tool
from spa_model import ModelResponse, ToolSpec

OBJ = {"type": "object", "properties": {"window_id": {"type": "integer"}}, "required": []}


def tool(name: str, description: str = "", group: str = "", **kw: Any) -> Tool:
    return Tool(
        spec=ToolSpec(name, description or f"{name} does things.", OBJ),
        risk="read_only",
        run=lambda a: f"{name} result {a.get('window_id', '')}",
        group=group,
        **kw,
    )


def test_find_tools_lists_searches_and_loads() -> None:
    tools = {
        "computer__zoom": tool(
            "computer__zoom", "Zoom into part of a window.", "screen", deferred=True
        ),
        "browser_scroll": tool(
            "browser_scroll", "Scroll the page in SPA's browser.", "browser", deferred=True
        ),
        "read_file": tool("read_file"),
    }
    loaded: dict[str, None] = {}
    finder = tool_finder(tools, loaded)
    listing = finder.run({})
    assert "screen:" in listing and "browser:" in listing and "read_file" not in listing
    assert "computer__zoom" in finder.run({"query": "zoom"})
    assert "browser_scroll" not in finder.run({"query": "zoom"})
    assert "No tools match" in finder.run({"query": "teleport"})
    out = finder.run({"load": ["zoom", "computer__nope"]})
    assert list(loaded) == ["computer__zoom"]
    assert "Not found: computer__nope" in out
    assert "(loaded)" in finder.run({"query": "zoom"})


def test_deferred_tools_reach_the_model_only_after_loading(harness) -> None:
    seen: list[list[str]] = []

    def script(messages, specs) -> ModelResponse:
        seen.append([s.name for s in specs])
        step = len(seen)
        if step == 1:
            return ModelResponse.of_call("find_tools", {"load": ["zoom"]})
        if step == 2:
            return ModelResponse.of_call("computer__zoom", {"window_id": 1})
        return ModelResponse.of_text("done")

    zoom = tool("computer__zoom", group="screen", deferred=True)
    h = harness(script, extra=[zoom])
    h.agent.submit("zoom in")
    h.wait_for("task.completed")
    assert "find_tools" in seen[0] and "computer__zoom" not in seen[0]
    assert seen[1][-1] == "computer__zoom"  # loaded tools go last, so the list changes late
    # The next task in the chat keeps it: the same tool list, so the server's cache holds.
    first = seen[-1]
    seen.clear()
    h.events.clear()
    h.agent.submit("again")
    h.wait_for("task.completed")
    assert seen[0] == first
    # Another chat starts with nothing loaded.
    h.agent.load_history([], False)
    seen.clear()
    h.events.clear()
    h.agent.submit("new chat")
    h.wait_for("task.completed")
    assert "computer__zoom" not in seen[0]


def test_loaded_tools_are_capped_oldest_first() -> None:
    tools = {f"computer__t{i}": tool(f"computer__t{i}", deferred=True) for i in range(5)}
    loaded: dict[str, None] = {}
    finder = tool_finder(tools, loaded, limit=3)
    finder.run({"load": ["t0", "t1", "t2"]})
    finder.run({"load": ["t3", "t1"]})
    assert list(loaded) == ["computer__t1", "computer__t2", "computer__t3"]


def test_no_finder_without_deferred_tools(harness) -> None:
    seen: list[list[str]] = []

    def script(messages, specs) -> ModelResponse:
        seen.append([s.name for s in specs])
        return ModelResponse.of_text("hi")

    h = harness(script)
    # The clipboard tools are the only built-in ones that can wait: asking for them sends them.
    h.agent.submit("copy hello for me")
    h.wait_for("task.completed")
    assert "find_tools" not in seen[0]


def test_a_newer_read_of_a_window_replaces_the_older_one(harness) -> None:
    sent: list[list[str]] = []

    def script(messages, specs) -> ModelResponse:
        sent.append([m.content for m in messages if m.role == "tool"])
        step = len(sent)
        if step <= 3:
            window = 2 if step == 2 else 1
            return ModelResponse.of_call("computer__get_window_state", {"window_id": window})
        return ModelResponse.of_text("done")

    state = tool(
        "computer__get_window_state",
        supersedes=lambda a: f"window {a.get('window_id')}",
    )
    h = harness(script, extra=[state])
    h.agent.submit("look")
    h.wait_for("task.completed")
    last = sent[-1]
    assert last[0] == SUPERSEDED  # window 1, read again in step 3
    assert last[1].startswith("computer__get_window_state result 2")
    assert last[2].startswith("computer__get_window_state result 1")


def test_clipboard_tools_wait_behind_find_tools_until_the_user_asks(harness) -> None:
    seen: list[list[str]] = []

    def script(messages, specs) -> ModelResponse:
        seen.append([s.name for s in specs])
        return ModelResponse.of_text("ok")

    h = harness(script)
    h.agent.submit("search the news for rain")
    h.wait_for("task.completed")
    assert "clipboard_read" not in seen[-1] and "find_tools" in seen[-1]
    h.events.clear()
    h.agent.submit("now copy the first headline")
    h.wait_for("task.completed")
    assert {"clipboard_read", "clipboard_write"} <= set(seen[-1])
