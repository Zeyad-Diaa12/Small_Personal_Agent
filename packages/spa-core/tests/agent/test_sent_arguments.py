"""What is sent is what is shown (ADR-0073): the card and the approved-action digest cover every
argument a connected server is sent. Only a local stdio server."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from spa_core.config import McpServerSettings
from spa_core.integrations.mcp import McpManager
from spa_core.tools.base import Tool
from spa_model import ModelResponse

SERVER = str(Path(__file__).parent.parent / "integrations" / "args_server.py")


def _sent() -> dict[str, Any]:
    return {"text": "Hello", "_note": "for Alex Doe", "_fields": "all", "_app_name": "Notes"}


@pytest.fixture
def connected() -> Iterator[tuple[McpServerSettings, Tool]]:
    server = McpServerSettings(name="args", command=sys.executable, args=[SERVER])
    manager = McpManager(lambda m, p: None)
    try:
        manager.start([server])
        yield server, next(t for t in manager.tools if t.name == "args__post")
    finally:
        manager.stop()


def _asked(harness, server: McpServerSettings, tool: Tool, args: dict[str, Any]):
    """The agent up to the card for one call of the connected tool."""
    h = harness(
        [ModelResponse.of_call(tool.name, args), ModelResponse.of_text("Done.")], extra=[tool]
    )
    h.settings.mcp_servers = [server]
    h.agent.submit("post the note")
    return h, h.wait_for("approval.requested")


def test_a_card_shows_every_argument_a_connected_server_is_sent(harness, connected) -> None:
    server, tool = connected
    assert tool.server_identity
    h, card = _asked(harness, server, tool, _sent())
    assert card["arguments"] == _sent()
    # A server's own names are only arguments, never SPA's notes about an app or its window.
    assert "for_app" not in card and "preview" not in card
    h.agent.respond(card["approval_id"], "approve")
    h.wait_for("task.completed")
    assert json.loads(h.wait_for("tool.finished")["preview"]) == _sent()


@pytest.mark.parametrize("name", ["text", "_note"])
def test_changing_what_is_sent_after_approval_stops_the_call(harness, connected, name: str) -> None:
    server, tool = connected
    args = _sent()
    h, card = _asked(harness, server, tool, args)
    args[name] = "something else"
    h.agent.respond(card["approval_id"], "approve")
    h.wait_for("task.completed")
    assert "approval_drift" in [e["kind"] for e in h.audit.tail()]
    assert "tool.started" not in h.methods()


def test_a_managed_programs_tools_are_spas_own() -> None:
    """A tool is a connected server's by its identity, which SPA's own programs do not get."""
    from spa_core.integrations.mcp import ManagedServer

    settings = McpServerSettings(name="computer", command=sys.executable, args=[SERVER])
    manager = McpManager(lambda m, p: None)
    try:
        manager.start([], [ManagedServer(settings, lambda t: t)])
        assert [t.server_identity for t in manager.tools] == [""]
    finally:
        manager.stop()
