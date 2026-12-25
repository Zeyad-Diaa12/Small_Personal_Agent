"""A tiny MCP server for tests: tells what environment variable and header it received.

Run as ``python echo_server.py`` (stdio) or ``python echo_server.py http <port>``
(streamable HTTP on 127.0.0.1). Only ever started by the tests, on this computer.
"""

import os
import sys

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent

server = MCPServer("echo")


@server.tool()
def show_env() -> str:
    """The value of SPA_TEST_KEY, or 'unset'."""
    return os.environ.get("SPA_TEST_KEY", "unset")


@server.tool()
def show_header(ctx: Context) -> str:
    """The value of the X-Api-Key header, or 'unset'."""
    headers = ctx.headers or {}
    return headers.get("x-api-key", "unset")


@server.tool()
def fail() -> str:
    """Fails, repeating the secret it was given."""
    raise ValueError("bad key " + os.environ.get("SPA_TEST_KEY", ""))


@server.tool()
def refuse(reason: str) -> CallToolResult:
    """Fails with the words it was given."""
    return CallToolResult(content=[TextContent(type="text", text=reason)], is_error=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "http":
        server.run("streamable-http", host="127.0.0.1", port=int(sys.argv[2]))
    else:
        server.run()
