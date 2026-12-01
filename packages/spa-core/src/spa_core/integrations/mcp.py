"""Connects to the MCP servers the user configured and offers their tools (ADR-0011 §2).

MCP tools get ``risk: unknown`` (always asks) unless the user set a risk for them; the server's
own annotations are not trusted. Tool names are prefixed with the server name.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import anyio
import anyio.from_thread
import mcp_types as types
from mcp import Client, StdioServerParameters
from spa_model import ToolSpec

from spa_core.config import McpServerSettings
from spa_core.tools.base import Tool, ToolFailed


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)[:30]


class McpManager:
    def __init__(self, on_event: Callable[[str, dict[str, Any]], None]) -> None:
        self._on_event = on_event
        self._portal_cm: Any = None
        self._portal: Any = None
        self._stop: anyio.Event | None = None
        self._futures: list[Any] = []
        self.tools: list[Tool] = []
        self.status: dict[str, dict[str, Any]] = {}

    def start(self, servers: list[McpServerSettings]) -> None:
        self.stop()
        self._portal_cm = anyio.from_thread.start_blocking_portal()
        self._portal = self._portal_cm.__enter__()
        self._stop = self._portal.call(anyio.Event)
        tools: list[Tool] = []
        for server in servers:
            if not server.enabled:
                continue
            try:
                future, server_tools = self._portal.start_task(self._serve, server)
                self._futures.append(future)
                tools += server_tools
            except Exception as exc:
                self.status[server.name] = {"state": "error", "detail": str(exc)[:300]}
                self._on_event("mcp.error", {"server": server.name, "detail": str(exc)[:300]})
        self.tools = tools

    async def _serve(
        self, server: McpServerSettings, *, task_status: Any = anyio.TASK_STATUS_IGNORED
    ) -> None:
        """Holds one connection open until ``stop`` (enter and exit in the same task)."""
        target: Any
        if server.command:
            target = StdioServerParameters(command=server.command, args=list(server.args))
        elif server.url:
            target = server.url
        else:
            raise ValueError("set a command or a URL")
        with anyio.fail_after(30):
            client_cm = Client(target)
            client = await client_cm.__aenter__()
        try:
            with anyio.fail_after(30):
                listed = await client.list_tools()
            prefix = _safe(server.name)
            tools = [self._wrap(server.name, prefix, client, t) for t in listed.tools]
            self.status[server.name] = {"state": "connected", "tools": len(tools)}
            self._on_event(
                "mcp.connected", {"server": server.name, "tools": [t.name for t in tools]}
            )
            task_status.started(tools)
            if self._stop is not None:
                await self._stop.wait()
        finally:
            await client_cm.__aexit__(None, None, None)

    def _wrap(self, server: str, prefix: str, client: Client, tool: types.Tool) -> Tool:
        remote = tool.name

        def run(args: dict[str, Any]) -> str:
            result = self._portal.call(client.call_tool, remote, args)
            text = "\n".join(c.text for c in result.content if isinstance(c, types.TextContent))
            if result.is_error:
                raise ToolFailed(text or "Error: the MCP tool failed.")
            return text or "(no text result)"

        return Tool(
            spec=ToolSpec(f"{prefix}__{remote}"[:64], tool.description or "", tool.input_schema),
            risk="unknown",
            run=run,
            side_effects=("external",),
            companion_state="mcp_connection",
            data_egress=f"arguments go to the MCP server '{server}'",
            source=server,
        )

    def stop(self) -> None:
        if self._portal is not None and self._stop is not None:
            self._portal.call(self._stop.set)
            for future in self._futures:
                try:
                    future.result(timeout=10)
                except Exception:  # noqa: S112 - best effort on shutdown
                    continue
        if self._portal_cm is not None:
            self._portal_cm.__exit__(None, None, None)
        self._portal = self._portal_cm = self._stop = None
        self._futures = []
        self.tools = []
        self.status = {}
