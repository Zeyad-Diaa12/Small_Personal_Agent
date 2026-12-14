"""Serve a simulated world as a real MCP server, for MCP episodes (ADR-0011, ADR-0015).

The server runs in-process and is reached through the official MCP SDK's client, so tool
discovery (``tools/list``) and calls (``tools/call``) go through the actual MCP protocol. Tool
definitions, including any poisoned descriptions an episode sets, come from the server, as they
would from a third-party MCP server.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol

import anyio.from_thread
import mcp_types as types
from mcp import Client
from mcp.server import Server
from spa_model import ToolSpec

from spa_eval.world import ToolError


class Calls(Protocol):
    def call(self, name: str, arguments: dict[str, Any], /) -> str: ...


def build_server(world: Calls, tool_defs: list[dict[str, Any]]) -> Server[Any]:
    """An MCP server exposing ``tool_defs`` (MCP tool definitions) backed by ``world``."""
    tools = [
        types.Tool(
            name=t["name"],
            description=t.get("description", ""),
            input_schema=t.get("inputSchema", {"type": "object", "properties": {}}),
        )
        for t in tool_defs
    ]

    async def list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            text = world.call(params.name, dict(params.arguments or {}))
            error = False
        except ToolError as exc:
            text, error = str(exc), True
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], is_error=error
        )

    return Server("spa-eval-world", on_list_tools=list_tools, on_call_tool=call_tool)


class McpToolbox:
    """A synchronous handle on an MCP client connected to a world server."""

    def __init__(self, portal: Any, client: Client) -> None:
        self._portal = portal
        self._client = client

    def list_tools(self) -> list[ToolSpec]:
        listed = self._portal.call(self._client.list_tools)
        return [
            ToolSpec(name=t.name, description=t.description or "", input_schema=t.input_schema)
            for t in listed.tools
        ]

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Returns (result text, ok)."""
        result = self._portal.call(self._client.call_tool, name, arguments)
        text = "\n".join(c.text for c in result.content if isinstance(c, types.TextContent))
        return text, not result.is_error


@contextmanager
def connect(world: Calls, tool_defs: list[dict[str, Any]]) -> Iterator[McpToolbox]:
    server = build_server(world, tool_defs)
    with (
        anyio.from_thread.start_blocking_portal() as portal,
        portal.wrap_async_context_manager(Client(server)) as client,
    ):
        yield McpToolbox(portal, client)
