"""Connects to MCP servers and offers their tools (ADR-0011 §2).

Tools of the servers the user configured get ``risk: unknown`` (always asks) unless the user set
a risk for them; the server's own annotations are not trusted. Servers SPA manages itself
(``ManagedServer``, such as computer use, ADR-0026) set each tool's risk in their adapter, and
their names are reserved. Tool names are prefixed with the server name.

A server is a program SPA starts (stdio) or a streamable-HTTP URL, on this computer or remote
(ADR-0031). Its environment variables, headers and sign-in tokens come from the secret store;
error texts are masked before anyone sees them.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Callable, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

import anyio
import anyio.from_thread
import httpx2
import mcp_types as types
from mcp import Client, StdioServerParameters
from mcp.client.stdio import get_default_environment
from mcp.client.streamable_http import streamable_http_client
from spa_model import ToolSpec

from spa_core.config import McpServerSettings, mcp_url_problem
from spa_core.integrations import mcp_oauth
from spa_core.storage.secrets import SecretStore
from spa_core.tools.base import Tool, ToolFailed
from spa_core.tools.builtin.skills import shield

CALL_TIMEOUT = 60.0  # seconds, per MCP request


def _safe(name: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_-]", "_", name))[:30]


def server_name_problem(servers: Sequence[McpServerSettings]) -> str | None:
    seen = {"builtin", "computer", "skills"}
    for server in servers:
        name = _safe(server.name).casefold()
        if not name or name in seen:
            return f"Choose a unique MCP server name for {server.name!r}."
        seen.add(name)
    return None


Adapter = Callable[[Tool], "Tool | None"]


@dataclass(frozen=True)
class ManagedServer:
    """An MCP server SPA runs itself: its tools pass through ``adapt``, which sets each tool's
    risk or drops it, and its process gets ``env`` on top of the safe default environment.
    With ``structured``, a tool's raw result is JSON ``{"text": ..., "structured": ...}`` (the
    MCP structured content) for the adapter to unpack; the model never sees it directly."""

    settings: McpServerSettings
    adapt: Adapter
    env: dict[str, str] = field(default_factory=dict)
    structured: bool = False
    timeout: float = CALL_TIMEOUT  # seconds per request; ``McpManager.restart`` after a hang


class McpManager:
    """Connections to MCP servers: the user's own, plus servers SPA manages itself (such as
    computer use), whose tools pass through an adapter that sets their risk and filters them."""

    def __init__(
        self, on_event: Callable[[str, dict[str, Any]], None], secrets: SecretStore | None = None
    ) -> None:
        self._on_event = on_event
        self.secrets = secrets if secrets is not None else SecretStore()
        self._portal_cm: Any = None
        self._portal: Any = None
        self._stop: anyio.Event | None = None
        self._futures: list[Any] = []
        # Each server's own stop signal, and SPA's own servers by name, so one can restart.
        self._stops: dict[str, Any] = {}
        self._managed: dict[str, tuple[ManagedServer, Any]] = {}
        self.tools: list[Tool] = []
        self.status: dict[str, dict[str, Any]] = {}

    def start(
        self,
        servers: list[McpServerSettings],
        managed: Sequence[ManagedServer] = (),
    ) -> None:
        self.stop()
        reserved = {"builtin", "computer", "skills"}
        reserved.update(_safe(m.settings.name).casefold() for m in managed)
        counts: dict[str, int] = {}
        for server in servers:
            name = _safe(server.name).casefold()
            counts[name] = counts.get(name, 0) + 1
        self._portal_cm = anyio.from_thread.start_blocking_portal()
        self._portal = self._portal_cm.__enter__()
        self._stop = self._portal.call(anyio.Event)
        tools: list[Tool] = []
        plan: list[tuple[McpServerSettings, ManagedServer | None]] = []
        for server in servers:
            if not server.enabled:
                continue
            name = _safe(server.name).casefold()
            if not name or name in reserved or counts[name] > 1:
                detail = f"the name '{server.name}' is reserved for SPA's own tools; rename it"
                self.status[server.name] = {"state": "error", "detail": detail}
                self._on_event("mcp.error", {"server": server.name, "detail": detail})
                continue
            problem = mcp_url_problem(server.url) if server.url and not server.command else None
            if problem:
                self.status[server.name] = {"state": "error", "detail": problem}
                self._on_event("mcp.error", {"server": server.name, "detail": problem})
                continue
            plan.append((server, None))
        plan += [(m.settings, m) for m in managed]
        for server, own in plan:
            try:
                stop = self._portal.call(anyio.Event)
                self._stops[server.name] = stop
                future, server_tools = self._portal.start_task(self._serve, server, own, stop)
                self._futures.append(future)
                if own is not None:
                    self._managed[server.name] = (own, future)
                tools += server_tools
            except Exception as exc:
                if _caused_by(exc, mcp_oauth.SignInNeeded):
                    detail = "sign in from this page to use this server"
                    self.status[server.name] = {"state": "sign_in", "detail": detail}
                else:
                    detail = self.secrets.mask(_message(exc))[:300]
                    self.status[server.name] = {"state": "error", "detail": detail}
                self._on_event("mcp.error", {"server": server.name, "detail": detail})
        self.tools = tools

    def env(self, server: McpServerSettings) -> dict[str, str] | None:
        """A stdio server's environment: the SDK's safe default plus the user's variables."""
        values = {k: self.secrets.get(f"mcp/{server.id}/env/{k}") for k in server.env_keys}
        given = {k: v for k, v in values.items() if v is not None}
        return {**get_default_environment(), **given} if given else None

    def headers(self, server: McpServerSettings) -> dict[str, str]:
        values = {k: self.secrets.get(f"mcp/{server.id}/header/{k}") for k in server.header_keys}
        return {k: v for k, v in values.items() if v is not None}

    def token_storage(self, server: McpServerSettings) -> mcp_oauth.SecretTokenStorage:
        return mcp_oauth.SecretTokenStorage(self.secrets, server.id, server.identity())

    def sign_in(self, server: McpServerSettings, open_browser: Callable[[str], Any]) -> None:
        """One browser sign-in, which only the user starts (blocks until it ends)."""
        problem = mcp_url_problem(server.url) if server.url else "this server has no URL"
        if problem:
            raise mcp_oauth.SignInFailed(problem)
        try:
            anyio.run(
                lambda: mcp_oauth.sign_in(
                    server.url, self.token_storage(server), open_browser, self.headers(server)
                )
            )
        except mcp_oauth.SignInFailed:
            raise
        except Exception as exc:
            raise mcp_oauth.SignInFailed(self.secrets.mask(_message(exc))[:300]) from exc

    def restart(self, name: str) -> bool:
        """Start one of SPA's own servers again as a new process: a request that hangs keeps a
        server busy for every later one (computer use, ADR-0038). True when it is back."""
        portal, entry = self._portal, self._managed.get(name)
        if portal is None or entry is None:
            return False
        own, old = entry
        stop = self._stops.get(name)
        if stop is not None:
            portal.call(stop.set)
        with contextlib.suppress(Exception):  # the old process closes with its client anyway
            old.result(timeout=10)
        self.tools = [t for t in self.tools if t.source != name]
        try:
            stop = portal.call(anyio.Event)
            self._stops[name] = stop
            future, tools = portal.start_task(self._serve, own.settings, own, stop)
        except Exception as exc:
            detail = self.secrets.mask(_message(exc))[:300]
            self.status[name] = {"state": "error", "detail": detail}
            self._on_event("mcp.error", {"server": name, "detail": detail})
            return False
        self._futures.append(future)
        self._managed[name] = (own, future)
        self.tools = [*self.tools, *tools]
        return True

    async def _serve(
        self,
        server: McpServerSettings,
        own: ManagedServer | None,
        stop: Any = None,
        *,
        task_status: Any = anyio.TASK_STATUS_IGNORED,
    ) -> None:
        """Holds one connection open until ``stop`` (enter and exit in the same task)."""
        target: Any
        stack = AsyncExitStack()
        if server.command:
            env = own.env if own is not None else self.env(server)
            target = StdioServerParameters(command=server.command, args=list(server.args), env=env)
        elif server.url:
            auth = (
                mcp_oauth.connect_auth(server.url, self.token_storage(server))
                if server.auth == "oauth"
                else None
            )
            http = httpx2.AsyncClient(
                headers=self.headers(server), auth=auth, timeout=mcp_oauth.TIMEOUT
            )
            await stack.enter_async_context(http)
            target = streamable_http_client(server.url, http_client=http)
        else:
            raise ValueError("set a command or a URL")
        host = server.host() if server.is_remote() else ""
        # The client's own timeout covers the handshake and every request. A cancel scope must
        # not wrap the connection itself: it stays open in this task until ``stop``.
        timeout = own.timeout if own is not None else CALL_TIMEOUT
        async with stack, Client(target, read_timeout_seconds=timeout) as client:
            listed = await client.list_tools()
            prefix = _safe(server.name)
            structured = own is not None and own.structured
            identity = server.identity() if own is None else ""
            tools = [
                self._wrap(server.name, prefix, client, t, structured, host, identity)
                for t in listed.tools
            ]
            if len({t.name for t in tools}) != len(tools):
                raise ValueError("The server exposes ambiguous tool names.")
            if own is not None:
                tools = [a for t in tools if (a := own.adapt(t)) is not None]
            self.status[server.name] = {"state": "connected", "tools": len(tools)}
            self._on_event(
                "mcp.connected", {"server": server.name, "tools": [t.name for t in tools]}
            )
            task_status.started(tools)
            if stop is not None:
                await stop.wait()
            elif self._stop is not None:
                await self._stop.wait()

    def _wrap(
        self,
        server: str,
        prefix: str,
        client: Client,
        tool: types.Tool,
        structured: bool = False,
        host: str = "",
        identity: str = "",
    ) -> Tool:
        remote = tool.name
        portal = self._portal

        def run(args: dict[str, Any]) -> str:
            result = portal.call(client.call_tool, remote, args)
            text = self.secrets.mask(
                "\n".join(c.text for c in result.content if isinstance(c, types.TextContent))
            )
            if result.is_error:
                raise ToolFailed(text or "Error: the MCP tool failed.")
            if structured:
                images = [
                    {"mime": c.mime_type, "data": c.data}
                    for c in result.content
                    if isinstance(c, types.ImageContent)
                ]
                return json.dumps(
                    {"text": text, "structured": result.structured_content, "images": images}
                )
            return text or "(no text result)"

        return Tool(
            # The server writes the description: it may not pose as a skill (ADR-0032).
            spec=ToolSpec(
                f"{prefix}__{remote}"[:64], shield(tool.description or ""), tool.input_schema
            ),
            risk="unknown",
            run=run,
            side_effects=("external",),
            companion_state="mcp_connection",
            data_egress=f"arguments go to the MCP server '{server}'"
            + (f" at {host}, off this computer" if host else ""),
            source=server,
            server_identity=identity,
            remote_name=remote,
            untrusted=True,
            # MCP servers mostly reach the user's own accounts (ADR-0041).
            private=lambda a: True,
        )

    def stop(self) -> None:
        if self._portal is not None and self._stop is not None:
            self._portal.call(self._stop.set)
            for stop in self._stops.values():
                self._portal.call(stop.set)
            for future in self._futures:
                try:
                    future.result(timeout=10)
                except Exception:  # noqa: S112 - best effort on shutdown
                    continue
        if self._portal_cm is not None:
            self._portal_cm.__exit__(None, None, None)
        self._portal = self._portal_cm = self._stop = None
        self._futures = []
        self._stops = {}
        self._managed = {}
        self.tools = []
        self.status = {}


def _caused_by(exc: BaseException, kind: type[BaseException]) -> bool:
    """Whether ``kind`` is behind ``exc``: in its causes or inside an exception group."""
    seen: set[int] = set()
    todo: list[BaseException] = [exc]
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, kind):
            return True
        if isinstance(e, BaseExceptionGroup):
            todo += list(e.exceptions)
        todo += [x for x in (e.__cause__, e.__context__) if x is not None]
    return False


def _message(exc: BaseException) -> str:
    """The innermost useful message of an exception group, else the exception's own."""
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return str(exc) or type(exc).__name__
