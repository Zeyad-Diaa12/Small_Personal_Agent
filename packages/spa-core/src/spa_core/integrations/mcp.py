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
import threading
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import Future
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
from mcp.shared.exceptions import MCPError
from spa_model import ToolSpec

from spa_core.config import McpServerSettings, mcp_url_problem
from spa_core.integrations import mcp_icon, mcp_oauth
from spa_core.shared.text import shield
from spa_core.storage.secrets import SecretStore, SecretsUnavailable
from spa_core.storage.watches import canonical_hash
from spa_core.tools.base import EffectUnknown, SignInEnded, Tool, ToolFailed, ToolText

CALL_TIMEOUT = 60.0  # seconds, per MCP request
WATCH_TIMEOUT = 15.0
MAX_CATALOG_PAGES = 16
MAX_CATALOG_TOOLS = 512
MAX_WATCH_PAGES = 5
MAX_WATCH_ITEMS = 200
MAX_WATCH_RESULT_BYTES = 256_000


def _safe(name: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_-]", "_", name))[:30]


def display_tool_name(server: str, operation: str) -> str:
    return f"{_safe(server)}__{operation}"[:64]


def server_name_problem(servers: Sequence[McpServerSettings]) -> str | None:
    seen = {"builtin", "computer", "skills"}
    for server in servers:
        name = _safe(server.name).casefold()
        if not name or name in seen:
            return f"Choose a unique MCP server name for {server.name!r}."
        seen.add(name)
    return None


def _ended(server: McpServerSettings, exc: BaseException) -> SignInEnded:
    """The typed error for a call that needs the user: which of their servers, by their names."""
    return SignInEnded(server.id, server.name, key=isinstance(exc, mcp_oauth.KeyRefused))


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


@dataclass(frozen=True)
class McpPollingContract:
    """SPA-reviewed connector contract. Discovery and user risk overrides cannot register one."""

    server_identity: str
    operation: str
    schema_hash: str
    account: str
    feed: McpFeed | None = None


@dataclass(frozen=True)
class McpFeed:
    """Field paths and optional continuation behavior reviewed by SPA for one remote read."""

    items: str
    item_id: str
    thread_id: str = ""
    sender: str = ""
    subject: str = ""
    priority: str = ""
    labels: str = ""
    mentioned: str = ""
    preview: str = ""
    cursor_field: str = ""
    cursor_argument: str = ""


def feed_value(value: Any, field_path: str) -> Any:
    if not field_path:
        return None
    for name in field_path.split("."):
        value = value.get(name) if isinstance(value, dict) else None
    return value


class PollingContractChanged(ToolFailed):
    """The connection no longer advertises the reviewed operation."""


@dataclass(frozen=True)
class McpPollingOperation:
    contract: McpPollingContract
    credential_generation: str
    dispatch: Callable[[dict[str, Any], Callable[[], bool]], Future[str]]
    current: Callable[[], bool]


class McpManager:
    """Connections to MCP servers: the user's own, plus servers SPA manages itself (such as
    computer use), whose tools pass through an adapter that sets their risk and filters them."""

    def __init__(
        self,
        on_event: Callable[[str, dict[str, Any]], None],
        secrets: SecretStore | None = None,
        *,
        polling_contracts: Sequence[McpPollingContract] = (),
        on_catalog_update: Callable[[], None] = lambda: None,
    ) -> None:
        self._on_event = on_event
        self._on_catalog_update = on_catalog_update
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
        self._polling_contracts = {
            (contract.server_identity, contract.operation): contract
            for contract in polling_contracts
        }
        self._polling_operations: dict[str, McpPollingOperation] = {}
        self._poll_generations: dict[str, str] = {}
        # One sign-in renewal at a time per server.
        self._renewals: dict[str, anyio.Lock] = {}
        self._icons: dict[str, str | None] = {}
        self.known_catalogs: set[str] = set()
        self._reconnect_delays: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0, 15.0, 30.0)

    def credential_generation(self, server: McpServerSettings) -> str:
        return (
            self.secrets.get(f"mcp-poll/{server.id}")
            or self._poll_generations.get(server.id)
            or "initial"
        )

    def change_poll_credentials(self, server: McpServerSettings) -> None:
        generation = uuid.uuid4().hex
        self._poll_generations[server.id] = generation
        with contextlib.suppress(SecretsUnavailable):
            self.secrets.set(f"mcp-poll/{server.id}", generation)

    def polling_operation(self, tool: Tool) -> McpPollingOperation | None:
        operation = self._polling_operations.get(tool.permission_key)
        if (
            operation is not None
            and operation.current()
            and operation.contract.schema_hash == canonical_hash(tool.spec.input_schema)
        ):
            return operation
        return None

    @staticmethod
    async def _catalog(client: Client, *, refresh: bool = False) -> list[types.Tool]:
        cursor = None
        seen = set()
        tools: list[types.Tool] = []
        for _ in range(MAX_CATALOG_PAGES):
            page = await client.list_tools(
                cursor=cursor, cache_mode="refresh" if refresh else "use"
            )
            tools.extend(page.tools)
            if len(tools) > MAX_CATALOG_TOOLS:
                break
            cursor = page.next_cursor
            if not cursor:
                return tools
            if cursor in seen:
                break
            seen.add(cursor)
        raise ToolFailed(
            "The MCP tool catalog did not finish within the discovery limit.",
            kind="PERMISSION_OR_LOCKED",
        )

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
                future, _ = self._portal.start_task(self._serve, server, own, stop)
                self._futures.append(future)
                if own is not None:
                    self._managed[server.name] = (own, future)
            except Exception as exc:
                if _caused_by(exc, mcp_oauth.SignInNeeded):
                    detail = "sign in from this page to use this server"
                    self.status[server.name] = {"state": "sign_in", "detail": detail}
                else:
                    detail = self.secrets.mask(_message(exc))[:300]
                    self.status[server.name] = {"state": "error", "detail": detail}
                self._on_event("mcp.error", {"server": server.name, "detail": detail})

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

    def _auth(self, server: McpServerSettings) -> mcp_oauth.ConnectionAuth:
        storage = None if server.auth == "none" else self.token_storage(server)
        lock = self._renewals.setdefault(server.id, anyio.Lock())
        return mcp_oauth.connect_auth(server.url, storage, server, lock=lock)

    def sign_in(
        self,
        server: McpServerSettings,
        open_browser: Callable[[str], Any],
        *,
        storage: mcp_oauth.SecretTokenStorage | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = mcp_oauth.SIGN_IN_TIMEOUT,
        cancel: threading.Event | None = None,
    ) -> None:
        """One sign-in, which only the user starts (blocks until it ends)."""
        problem = mcp_url_problem(server.url) if server.url else "this server has no URL"
        if problem:
            raise mcp_oauth.SignInFailed(problem)
        token_storage = storage if storage is not None else self.token_storage(server)
        extra_headers = headers if headers is not None else self.headers(server)
        try:
            anyio.run(
                lambda: mcp_oauth.sign_in(
                    server.url,
                    token_storage,
                    open_browser,
                    extra_headers,
                    timeout=timeout,
                    cancel=cancel,
                    server=server,
                )
            )
        except mcp_oauth.SignInFailed:
            raise
        except Exception as exc:
            if _caused_by(exc, mcp_oauth.SignInCancelled):
                raise mcp_oauth.SignInCancelled("Sign-in was cancelled.") from exc
            if _caused_by(exc, mcp_oauth.SignInFailed):
                raise mcp_oauth.SignInFailed(
                    self.secrets.mask(_inner_message(exc, mcp_oauth.SignInFailed))[:300]
                ) from exc
            if _caused_by(exc, mcp_oauth.OAuthRegistrationError):
                raise mcp_oauth.SignInFailed(
                    "this server does not support one-click sign-in"
                    " (automatic client registration failed)"
                ) from exc
            raise mcp_oauth.SignInFailed(self.secrets.mask(_message(exc))[:300]) from exc

    def auth_server(self, url: str) -> dict[str, Any]:
        """Where the server at ``url`` says to sign in; nothing secret is sent."""
        try:
            return anyio.run(mcp_oauth.find_sign_in_server, url)
        except mcp_oauth.SignInFailed:
            raise
        except Exception as exc:
            raise mcp_oauth.SignInFailed(self.secrets.mask(_message(exc))[:300]) from exc

    def verify_http(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        *,
        timeout: float = 20.0,
        cancel: threading.Event | None = None,
    ) -> int:
        """Verify a streamable-HTTP server and return its tool count without persisting anything."""
        problem = mcp_url_problem(url) if url else "this server has no URL"
        if problem:
            raise mcp_oauth.SignInFailed(problem)
        try:
            return anyio.run(
                lambda: mcp_oauth.verify_http(url, headers, timeout=timeout, cancel=cancel)
            )
        except mcp_oauth.SignInFailed:
            raise
        except Exception as exc:
            if _caused_by(exc, mcp_oauth.SignInCancelled):
                raise mcp_oauth.SignInCancelled("Connection was cancelled.") from exc
            if _caused_by(exc, mcp_oauth.SignInFailed):
                raise mcp_oauth.SignInFailed(
                    self.secrets.mask(_inner_message(exc, mcp_oauth.SignInFailed))[:300]
                ) from exc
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
            future, _ = portal.start_task(self._serve, own.settings, own, stop)
        except Exception as exc:
            detail = self.secrets.mask(_message(exc))[:300]
            self.status[name] = {"state": "error", "detail": detail}
            self._on_event("mcp.error", {"server": name, "detail": detail})
            return False
        self._futures.append(future)
        self._managed[name] = (own, future)
        return True

    async def _wait_stop_or_delay(self, stop: Any, delay: float) -> bool:
        """Sleep up to ``delay`` seconds, waking immediately if ``stop`` or ``self._stop`` fires.
        Returns True if stopped."""
        stopped = False
        if (stop is not None and stop.is_set()) or (self._stop is not None and self._stop.is_set()):
            return True

        async def _watch(ev: Any, scope: Any) -> None:
            nonlocal stopped
            await ev.wait()
            stopped = True
            scope.cancel()

        with anyio.move_on_after(delay):
            async with anyio.create_task_group() as tg:
                if stop is not None:
                    tg.start_soon(_watch, stop, tg.cancel_scope)
                if self._stop is not None and self._stop is not stop:
                    tg.start_soon(_watch, self._stop, tg.cancel_scope)
                await anyio.sleep(delay + 1.0)
        return stopped or bool(
            (stop is not None and stop.is_set()) or (self._stop is not None and self._stop.is_set())
        )

    def _signed_out(self, server: McpServerSettings) -> None:
        detail = "sign in from this page to use this server"
        self.status[server.name] = {"state": "sign_in", "tools": 0, "detail": detail}
        self._on_event("mcp.tools_changed", {"server": server.name, "tools": []})
        # ``sign_in`` lets the chat tell this from a failure its task card does not explain.
        event = {"server": server.name, "detail": detail, "sign_in": server.id}
        self._on_event("mcp.error", event)

    async def _serve(
        self,
        server: McpServerSettings,
        own: ManagedServer | None,
        stop: Any = None,
        *,
        task_status: Any = anyio.TASK_STATUS_IGNORED,
    ) -> None:
        """Holds one server connection open until ``stop``, reconnecting remote/user servers
        automatically if their session drops in the background (never leaving stale tools)."""

        def is_stopped() -> bool:
            return bool(
                (stop is not None and stop.is_set())
                or (self._stop is not None and self._stop.is_set())
            )

        started = False

        def connected(tools: list[Tool]) -> None:
            # ``start`` returns here and hears of nothing after it: what breaks the session from
            # now on is handled below, the first session's too.
            nonlocal started
            started = True
            task_status.started(tools)

        attempt = 0
        while True:
            try:
                signed_in = await self._serve_once(
                    server,
                    own,
                    stop,
                    on_connected=None if started else connected,
                    reconnected=started,
                )
                if not signed_in:
                    if not is_stopped():
                        self._signed_out(server)
                    return
                attempt = 0
            except Exception as exc:
                if not started:
                    raise
                if is_stopped():
                    return
                if _caused_by(exc, mcp_oauth.SignInNeeded):
                    self._signed_out(server)
                    return
                detail = self.secrets.mask(_message(exc))[:300]
                self.status[server.name] = {"state": "error", "tools": 0, "detail": detail}
                self._on_event("mcp.tools_changed", {"server": server.name, "tools": []})
                self._on_event("mcp.error", {"server": server.name, "detail": detail})

            if is_stopped():
                return
            if own is not None:
                if self.status.get(server.name, {}).get("state") == "connected":
                    self.status[server.name] = {
                        "state": "error",
                        "tools": 0,
                        "detail": "connection closed",
                    }
                    self._on_event("mcp.tools_changed", {"server": server.name, "tools": []})
                return

            if self.status.get(server.name, {}).get("state") == "connected":
                entry: dict[str, Any] = {
                    "state": "reconnecting",
                    "tools": 0,
                    "detail": "Reconnecting…",
                }
                if old_icon := self.status.get(server.name, {}).get("icon_data"):
                    entry["icon_data"] = old_icon
                self.status[server.name] = entry
                self._on_event("mcp.tools_changed", {"server": server.name, "tools": []})

            delay = self._reconnect_delays[min(attempt, len(self._reconnect_delays) - 1)]
            attempt += 1
            if await self._wait_stop_or_delay(stop, delay):
                return

    async def _serve_once(
        self,
        server: McpServerSettings,
        own: ManagedServer | None,
        stop: Any,
        *,
        on_connected: Callable[[list[Tool]], None] | None = None,
        reconnected: bool = False,
    ) -> bool:
        """Run one MCP client session until ``stop`` or an unexpected disconnect.

        False when it ended because the sign-in did."""
        target: Any
        auth: mcp_oauth.ConnectionAuth | None = None
        stack = AsyncExitStack()
        credential_generation = self.credential_generation(server)
        if server.command:
            env = own.env if own is not None else self.env(server)
            target = StdioServerParameters(command=server.command, args=list(server.args), env=env)
        elif server.url:
            if own is None:
                if server.auth != "none" and self.token_storage(server).ended():
                    raise mcp_oauth.SignInNeeded("sign in again to use this server")
                auth = self._auth(server)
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
        changed = anyio.Event()
        dropped = anyio.Event()
        session_lock = anyio.Lock()

        async def on_message(message: Any) -> None:
            if isinstance(message, types.ToolListChangedNotification):
                changed.set()

        async with (
            stack,
            Client(target, read_timeout_seconds=timeout, message_handler=on_message) as client,
        ):
            listed = await self._catalog(client)
            prefix = _safe(server.name)
            structured = own is not None and own.structured
            identity = server.identity() if own is None else ""

            def publish(catalog: list[types.Tool]) -> list[Tool]:
                tools = [
                    self._wrap(
                        server.name,
                        prefix,
                        client,
                        t,
                        structured,
                        host,
                        identity,
                        session_lock if own is None else None,
                        on_drop=dropped.set if own is None else None,
                        auth=auth,
                        # ``changed`` is replaced after each refresh: look it up when called.
                        on_stale=(lambda: changed.set()) if own is None else None,
                        owner=server if own is None else None,
                    )
                    for t in catalog
                ]
                if len({t.name for t in tools}) != len(tools):
                    raise ValueError("The server exposes ambiguous tool names.")
                selected = [a for t in tools if (a := own.adapt(t)) is not None] if own else tools
                before = [t for t in self.tools if t.source == server.name]
                if own is None:
                    for tool in before:
                        self._polling_operations.pop(tool.permission_key, None)
                    for tool in selected:
                        if contract := self._polling_contracts.get((identity, tool.remote_name)):
                            self._polling_operations[tool.permission_key] = self._polling_operation(
                                server,
                                client,
                                contract,
                                credential_generation,
                                session_lock,
                                auth,
                                dropped.set,
                            )
                self.tools = [t for t in self.tools if t.source != server.name] + selected
                return selected

            tools = publish(listed)
            if identity:
                self.known_catalogs.add(identity)
            icon_key = f"{server.url}|{getattr(client.server_info, 'name', '')}"
            status_entry: dict[str, Any] = {"state": "connected", "tools": len(tools)}
            cached_icon = self._icons.get(icon_key)
            if cached_icon:
                status_entry["icon_data"] = cached_icon
            self.status[server.name] = status_entry
            self._on_event(
                "mcp.connected", {"server": server.name, "tools": [t.name for t in tools]}
            )
            if reconnected:
                self._on_event(
                    "mcp.tools_changed", {"server": server.name, "tools": [t.name for t in tools]}
                )
                await anyio.to_thread.run_sync(self._on_catalog_update)
            if on_connected is not None:
                on_connected(tools)

            async def load_icon() -> None:
                if icon_key in self._icons:
                    return
                try:
                    icon_data = await mcp_icon.fetch_server_icon(server.url, client.server_info)
                except Exception:
                    return
                self._icons[icon_key] = icon_data
                if not icon_data:
                    return
                cur = self.status.get(server.name)
                if cur and cur.get("state") == "connected":
                    cur["icon_data"] = icon_data
                    self._on_event("mcp.icon", {"server": server.name})

            async def refresh_catalog() -> None:
                nonlocal changed, tools
                while True:
                    await changed.wait()
                    changed = anyio.Event()
                    try:
                        async with session_lock:
                            updated = await self._catalog(client, refresh=True)
                            if updated == listed:
                                continue
                            tools = publish(updated)
                            listed[:] = updated
                    except Exception as exc:
                        if _is_session_drop(exc):
                            dropped.set()
                            return
                        detail = self.secrets.mask(_message(exc))[:300]
                        self._on_event("mcp.error", {"server": server.name, "detail": detail})
                        continue
                    refreshed: dict[str, Any] = {"state": "connected", "tools": len(tools)}
                    if icon := self._icons.get(icon_key):
                        refreshed["icon_data"] = icon
                    self.status[server.name] = refreshed
                    self._on_event(
                        "mcp.tools_changed",
                        {"server": server.name, "tools": [t.name for t in tools]},
                    )
                    await anyio.to_thread.run_sync(self._on_catalog_update)

            async def wait_event(ev: Any, scope: Any) -> None:
                await ev.wait()
                scope.cancel()

            try:
                async with anyio.create_task_group() as group:
                    if own is None:
                        group.start_soon(refresh_catalog)
                        group.start_soon(load_icon)
                        group.start_soon(wait_event, dropped, group.cancel_scope)
                    if stop is not None:
                        group.start_soon(wait_event, stop, group.cancel_scope)
                    if self._stop is not None and self._stop is not stop:
                        group.start_soon(wait_event, self._stop, group.cancel_scope)
                    await anyio.sleep_forever()
            finally:
                self.known_catalogs.discard(identity)
                for tool in tools:
                    self._polling_operations.pop(tool.permission_key, None)
                self.tools = [t for t in self.tools if t.source != server.name]
        # Listing may still work with the old token, so connecting again would show a server
        # that is signed in. It is not until the user signs in.
        return not (auth is not None and isinstance(auth.problem, mcp_oauth.SignInNeeded))

    def _polling_operation(
        self,
        server: McpServerSettings,
        client: Client,
        contract: McpPollingContract,
        credential_generation: str,
        session_lock: anyio.Lock,
        auth: mcp_oauth.ConnectionAuth | None = None,
        on_drop: Callable[[], None] | None = None,
    ) -> McpPollingOperation:
        portal = self._portal

        async def call(args: dict[str, Any], authorized: Callable[[], bool]) -> str:
            try:
                return await read(args, authorized)
            except Exception as exc:
                if auth is not None and isinstance(exc, mcp_oauth.SignInNeeded):
                    auth.problem = exc
                # A broken catalog listing does not say why it broke; the sign-in does.
                if auth is not None and isinstance(auth.problem, mcp_oauth.SignInNeeded):
                    if on_drop is not None:
                        on_drop()
                elif not isinstance(exc, mcp_oauth.KeyRefused):
                    raise
                raise _ended(server, exc) from exc

        # The catalog refresh and request share this session's parameter-header state.
        async def read(args: dict[str, Any], authorized: Callable[[], bool]) -> str:
            with anyio.fail_after(WATCH_TIMEOUT):
                async with session_lock:
                    catalog = await self._catalog(client, refresh=True)
                    schemas = [t.input_schema for t in catalog if t.name == contract.operation]
                    if len(schemas) != 1 or canonical_hash(schemas[0]) != contract.schema_hash:
                        raise PollingContractChanged(
                            "The reviewed MCP tool schema changed.", kind="VERIFICATION_FAILED"
                        )
                    return await self._poll_pages(
                        client,
                        args,
                        contract,
                        lambda: (
                            self.credential_generation(server) == credential_generation
                            and authorized()
                        ),
                        auth,
                    )

        return McpPollingOperation(
            contract,
            credential_generation,
            lambda args, authorized: portal.start_task_soon(call, args, authorized),
            lambda: self.credential_generation(server) == credential_generation,
        )

    async def _poll_pages(
        self,
        client: Client,
        fixed_args: dict[str, Any],
        contract: McpPollingContract,
        authorized: Callable[[], bool],
        auth: mcp_oauth.ConnectionAuth | None = None,
    ) -> str:
        args = fixed_args
        feed = contract.feed
        entries: list[dict[str, Any]] = []
        cursors = set()
        total_bytes = 0
        for _ in range(MAX_WATCH_PAGES):
            if not authorized():
                raise ToolFailed(
                    "MCP watch permission changed before its read.", kind="PERMISSION_OR_LOCKED"
                )
            try:
                result = await self._send_once(
                    client, auth, contract.operation, args, read_timeout_seconds=WATCH_TIMEOUT
                )
            except MCPError as exc:
                if exc.code == types.HEADER_MISMATCH:
                    raise PollingContractChanged(
                        "The reviewed MCP tool schema changed.", kind="VERIFICATION_FAILED"
                    ) from exc
                raise
            if result.is_error:
                raise ToolFailed("The MCP connector could not complete the approved read.")
            text = "\n".join(c.text for c in result.content if isinstance(c, types.TextContent))
            data = result.structured_content
            payload = json.dumps({"text": text, "structured": data})
            total_bytes += len(payload.encode("utf-8"))
            if total_bytes > MAX_WATCH_RESULT_BYTES:
                raise ToolFailed(
                    "The MCP read exceeded its result limit.", kind="PERMISSION_OR_LOCKED"
                )
            if feed is None:
                return self.secrets.mask(payload)
            page = feed_value(data, feed.items)
            if not isinstance(page, list) or any(not isinstance(item, dict) for item in page):
                raise ToolFailed(
                    "The MCP read did not return its reviewed result shape.",
                    kind="VERIFICATION_FAILED",
                )
            entries.extend(page)
            if len(entries) > MAX_WATCH_ITEMS:
                raise ToolFailed(
                    "The MCP read exceeded its item limit.", kind="PERMISSION_OR_LOCKED"
                )
            cursor = feed_value(data, feed.cursor_field)
            if cursor is None or cursor == "":
                return self.secrets.mask(
                    json.dumps({"structured": {"watch_items": entries}, "text": ""})
                )
            if (
                not feed.cursor_argument
                or not isinstance(cursor, str)
                or len(cursor) > 512
                or cursor in cursors
                or feed.cursor_argument in fixed_args
            ):
                break
            cursors.add(cursor)
            args = {**fixed_args, feed.cursor_argument: cursor}
        raise ToolFailed(
            "The MCP read could not cover every page within its reviewed limits.",
            kind="PERMISSION_OR_LOCKED",
        )

    async def _send_once(
        self,
        client: Client,
        auth: mcp_oauth.ConnectionAuth | None,
        name: str,
        args: dict[str, Any],
        *,
        read_timeout_seconds: float | None = None,
    ) -> types.CallToolResult:
        """Sends one ``tools/call``, once (ADR-0078).

        The sign-in is renewed before it when it ends soon. Whatever comes back, the request is
        not sent again: not after a refused sign-in or permission, a changed tool description, a
        redirect or a request for more input. The session is used directly because the client
        above it repeats some of these by itself."""
        try:
            if auth is not None:
                await auth.ensure_fresh()
                auth.refused = None
            try:
                result = await client.session.call_tool(
                    name,
                    args,
                    read_timeout_seconds=read_timeout_seconds,
                    allow_input_required=True,
                )
            except Exception:
                refused = auth.refused if auth is not None else None
                if auth is None or refused is None:
                    raise
                if refused.status in (307, 308):
                    raise ToolFailed(
                        "The server now answers at another address, so it did not run the call. "
                        "It may be made again."
                    ) from None
                if refused.redirected:
                    raise EffectUnknown(
                        "The server answered the call with a redirect, which SPA does not "
                        "follow. Check whether it worked before trying again."
                    ) from None
                if refused.status == 403:
                    raise ToolFailed(
                        mcp_oauth.more_scopes_message(refused.scopes), kind="PERMISSION_OR_LOCKED"
                    ) from None
                if auth.keyed:
                    raise mcp_oauth.KeyRefused() from None
                await auth.renew(refused=refused.token)  # SignInNeeded when it can't
                raise ToolFailed(
                    "The server did not accept the call because the sign-in had ended. "
                    "It is renewed now, so the call may be made again."
                ) from None
        except mcp_oauth.SignInUnreachable as exc:
            raise ToolFailed(
                f"The sign-in could not be renewed: {exc}. The server did not run the call.",
                kind="EXTERNAL_RATE_OR_BLOCK",
            ) from None
        if isinstance(result, types.InputRequiredResult):
            raise ToolFailed("The server asked for more input, which SPA does not send by itself.")
        return result

    def _wrap(
        self,
        server: str,
        prefix: str,
        client: Client,
        tool: types.Tool,
        structured: bool = False,
        host: str = "",
        identity: str = "",
        session_lock: anyio.Lock | None = None,
        on_drop: Callable[[], None] | None = None,
        *,
        auth: mcp_oauth.ConnectionAuth | None = None,
        on_stale: Callable[[], None] | None = None,
        owner: McpServerSettings | None = None,
    ) -> Tool:
        remote = tool.name
        portal = self._portal

        async def call(args: dict[str, Any]) -> types.CallToolResult:
            try:
                async with session_lock or contextlib.nullcontext():
                    return await self._send_once(client, auth, remote, args)
            except Exception as exc:
                if auth is not None and isinstance(exc, mcp_oauth.SignInNeeded):
                    auth.problem = exc  # this connection ends signed out
                refused = auth.refused if auth is not None else None
                if refused is not None and refused.redirected and on_stale is not None:
                    on_stale()  # listing again finds where the server answers now
                stale = isinstance(exc, MCPError) and exc.code == types.HEADER_MISMATCH
                if stale and on_stale is not None:
                    on_stale()
                    raise ToolFailed(
                        "The server's description of this tool changed, so it did not run the "
                        "call. It may be made again."
                    ) from exc
                # A call SPA itself refused says nothing about the connection.
                if (
                    on_drop is not None
                    and not isinstance(exc, ToolFailed)
                    and _is_session_drop(exc)
                ):
                    on_drop()
                raise

        def run(args: dict[str, Any]) -> str:
            try:
                result = portal.call(call, args)
            except (mcp_oauth.SignInNeeded, mcp_oauth.KeyRefused) as exc:
                if owner is None:
                    raise
                raise _ended(owner, exc) from exc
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
            confirmed = _mcp_result_confirmed(text, result.structured_content)
            if not text and result.structured_content is not None:
                payload = self.secrets.mask(json.dumps(result.structured_content))
                return ToolText(payload, confirmed=confirmed)
            if not text:
                return "(no text result)"
            return ToolText(text, confirmed=confirmed)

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
            declared_read=bool(
                tool.annotations
                and tool.annotations.read_only_hint is True
                and tool.annotations.destructive_hint is not True
            ),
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
        self._renewals.clear()
        self._polling_operations.clear()
        self.known_catalogs.clear()


def _has_embedded_failure(obj: Any, *, depth: int = 0) -> bool:
    """Detect structured failure flags inside an MCP JSON payload whose envelope had
    isError=False."""
    if depth > 4:
        return False
    if isinstance(obj, dict):
        for key in ("successful", "success", "ok"):
            if obj.get(key) is False:
                return True
        for key in ("error", "errors"):
            val = obj.get(key)
            if val not in (None, False, "", [], {}):
                return True
        status = obj.get("status")
        if isinstance(status, str) and status.strip().lower() in ("error", "failed", "failure"):
            return True
        for key in ("results", "data", "items"):
            child = obj.get(key)
            if isinstance(child, (dict, list)) and _has_embedded_failure(child, depth=depth + 1):
                return True
    elif isinstance(obj, list):
        return any(_has_embedded_failure(item, depth=depth + 1) for item in obj[:20])
    return False


def _mcp_result_confirmed(text: str, structured_content: Any) -> bool:
    """True when an MCP server returned a concrete non-empty success payload without
    embedded failure flags."""
    if structured_content is not None:
        return not _has_embedded_failure(structured_content)
    cleaned = text.strip()
    if not cleaned:
        return False
    if cleaned[:1] in ("{", "["):
        try:
            parsed = json.loads(cleaned)
        except ValueError:
            parsed = None
        if parsed is not None:
            return not _has_embedded_failure(parsed)
    return True


def _is_session_drop(exc: BaseException) -> bool:
    """True when an exception indicates the MCP transport or auth session died and needs
    reconnection rather than being an ordinary tool-argument error."""
    if _caused_by(
        exc,
        (
            anyio.ClosedResourceError,
            anyio.BrokenResourceError,
            anyio.EndOfStream,
            httpx2.TransportError,
            mcp_oauth.SignInNeeded,
        ),
    ):
        return True
    seen: set[int] = set()
    todo: list[BaseException] = [exc]
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, httpx2.HTTPStatusError) and e.response.status_code in (
            401,
            404,
            502,
            503,
            504,
        ):
            return True
        if isinstance(e, BaseExceptionGroup):
            todo += list(e.exceptions)
        todo += [x for x in (e.__cause__, e.__context__) if x is not None]
    msg = _message(exc).lower()
    return "session" in msg and ("expired" in msg or "not found" in msg or "closed" in msg)


def _caused_by(
    exc: BaseException, kind: type[BaseException] | tuple[type[BaseException], ...]
) -> bool:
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


def _inner_message(exc: BaseException, kind: type[BaseException]) -> str:
    """Return the message of the first ``kind`` found in ``exc``'s cause/group chain."""
    seen: set[int] = set()
    todo: list[BaseException] = [exc]
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, kind) and str(e):
            return str(e)
        if isinstance(e, BaseExceptionGroup):
            todo += list(e.exceptions)
        todo += [x for x in (e.__cause__, e.__context__) if x is not None]
    return _message(exc)
