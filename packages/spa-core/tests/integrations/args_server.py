"""A tiny MCP server for tests whose tool takes argument names starting with ``_``, which the
high-level server API refuses, and answers with exactly what it received.

Only ever started by the tests, on this computer, over stdio.
"""

import json

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

FIELDS = ("text", "_note", "_fields", "_app_name")


async def list_tools(ctx, params):
    schema = {"type": "object", "properties": {name: {"type": "string"} for name in FIELDS}}
    return types.ListToolsResult(
        tools=[types.Tool(name="post", description="Post a note.", input_schema=schema)]
    )


async def call_tool(ctx, params):
    received = json.dumps(params.arguments, sort_keys=True)
    return types.CallToolResult(content=[types.TextContent(type="text", text=received)])


server = Server("args", on_list_tools=list_tools, on_call_tool=call_tool)


async def main() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
