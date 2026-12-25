"""MCP lifecycle, secrets, sign-ins, marketplace and computer-use service.

ADR-0026, ADR-0031, ADR-0068, ADR-0078."""

from __future__ import annotations

import re
import subprocess
import threading
import time
import uuid
import webbrowser
from collections.abc import Callable
from dataclasses import asdict, replace
from typing import Any, Protocol

from spa_core.config import Settings, mcp_url_problem
from spa_core.config.mcp import MAX_SECRET, OWN_CLIENT_AUTH
from spa_core.config.settings import McpServerSettings, secret_key_problem
from spa_core.integrations import cua, mcp_catalog, mcp_oauth
from spa_core.integrations.cua.own_browser import OwnBrowser
from spa_core.integrations.mcp import ManagedServer, McpManager
from spa_core.integrations.mcp_catalog import BundledCatalog, normalize_mcp_url
from spa_core.shared.urls import url_host
from spa_core.storage.audit import AuditLog
from spa_core.storage.secrets import MASK, MIN_MASKED, SecretStore

_RESERVED_NAMES = frozenset({"builtin", "computer", "skills"})
_CONNECT_MODES = ("oauth", "api_key", "none", *OWN_CLIENT_AUTH)
_BROWSER_SIGN_IN = ("oauth", "own_app")  # who the user signs in as can change


def end_permissions(settings: Settings, identities: set[str]) -> bool:
    """Takes back what the user allowed for these servers: trusted for Auto and every setting
    that lets a tool of theirs ask less. Stricter settings stay. True if anything changed."""
    changed = False
    for server in settings.mcp_servers:
        if server.identity() in identities and server.trusted_for_auto:
            server.trusted_for_auto, changed = False, True
    prefixes = tuple(f"mcp/{identity}/" for identity in identities)
    approvals = {
        key: value
        for key, value in settings.tool_approvals.items()
        if not (key.startswith(prefixes) and value == "never")
    }
    risks = {
        key: value
        for key, value in settings.risk_overrides.items()
        if not key.startswith(prefixes) or value in ("destructive", "unknown")
    }
    allowed = [key for key in settings.always_allow if not key.startswith(prefixes)]
    if (approvals, risks, allowed) != (
        settings.tool_approvals,
        settings.risk_overrides,
        settings.always_allow,
    ):
        settings.tool_approvals, settings.risk_overrides = approvals, risks
        settings.always_allow, changed = allowed, True
    return changed


def keeps_app_secret(before: McpServerSettings | None, after: McpServerSettings | None) -> bool:
    """The secret of the user's own app stays while the address, the client ID and the
    sign-in server do, so it never follows to another sign-in server (ADR-0078)."""
    if before is None or after is None:
        return True
    same_app = (before.url, before.client_id) == (after.url, after.client_id)
    return same_app and before.issuer in ("", after.issuer)


def _secret_problem(value: str) -> str | None:
    if not value or len(value) > MAX_SECRET or any(c in value for c in "\r\n\0"):
        return "The client secret must be one line of at most 8192 characters."
    return None


def _safe_server_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)[:30].strip()
    return cleaned or "server"


def _unique_server_name(desired: str, existing: list[McpServerSettings]) -> str:
    taken = set(_RESERVED_NAMES)
    for server in existing:
        taken.add(re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_-]", "_", server.name))[:30].casefold())
    base = _safe_server_name(desired)
    candidate = base
    suffix = 2
    while (
        not candidate
        or re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_-]", "_", candidate))[:30].casefold() in taken
    ):
        tag = f"-{suffix}"
        candidate = f"{base[: 30 - len(tag)]}{tag}"
        suffix += 1
    return candidate


def _mask_extra(text: str, extra: tuple[str, ...]) -> str:
    for value in sorted((v for v in extra if len(v) >= MIN_MASKED), key=len, reverse=True):
        text = text.replace(value, MASK)
    return text


def _signed_in_entries(store: SecretStore, server_id: str, identity: str) -> dict[str, str]:
    """Everything a sign-in kept for this identity, by entry name: without the expiry beside the
    token, an expired one looks valid."""
    prefix = f"mcp/{server_id}/oauth/{identity}/"
    return {n: v for n in store.names(prefix) if (v := store.get(prefix + n)) is not None}


class ApplySettings(Protocol):
    def __call__(
        self, new: Settings, *, mcp_credentials: tuple[str, dict[str, str]] | None = None
    ) -> None: ...


class McpService:
    """Coordinates MCP servers, marketplace connect/cancel, cua-driver, secrets, and OAuth."""

    def __init__(
        self,
        mcp: McpManager,
        get_secrets: Callable[[], SecretStore],
        *,
        get_settings: Callable[[], Settings],
        apply_settings: ApplySettings | None = None,
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
        closing: threading.Event,
        on_start: Callable[[], None] | None = None,
        invalidate_read_grants: Callable[[str], None] = lambda identity: None,
        invalidate_read_tools: Callable[[set[str]], None] = lambda keys: None,
        reconcile_read_grant_schemas: Callable[[], None] = lambda: None,
        access_lock: Any = None,
        get_catalog: Callable[[], BundledCatalog] = mcp_catalog.load_catalog,
        search_registry_fn: Callable[[str], list[dict[str, Any]]] = mcp_catalog.search_registry,
        open_browser: Callable[[str], Any] | None = None,
        sign_in_timeout: float = mcp_oauth.SIGN_IN_TIMEOUT,
        own_browser: OwnBrowser | None = None,
    ) -> None:
        self._own_browser = own_browser
        self._mcp = mcp
        self._get_secrets = get_secrets
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._audit = audit
        self._emit = emit
        self._closing = closing
        self._on_start = on_start
        self._invalidate_read_grants = invalidate_read_grants
        self._invalidate_read_tools = invalidate_read_tools
        self._reconcile_read_grant_schemas = reconcile_read_grant_schemas
        self._lock = threading.Lock()
        self._access_lock = access_lock if access_lock is not None else threading.RLock()
        self._next_poll_restart = 0.0
        self._restart_lock = threading.Lock()
        self._connect_lock = threading.Lock()
        self._active_connects: dict[str, dict[str, Any]] = {}
        self._get_catalog = get_catalog
        self._search_registry = search_registry_fn
        self._open_browser = open_browser
        self._sign_in_timeout = sign_in_timeout

    def _browser(self) -> Callable[[str], Any]:
        return self._open_browser if self._open_browser is not None else webbrowser.open

    def open_link(self, url: str) -> dict[str, Any]:
        """Open a docs or key page the user clicked, in their own browser (ADR-0068).

        The companion's web view drops links that ask for a new window, so the core opens them.
        Only remote ``https://`` pages: some addresses come from the MCP Registry.
        """
        cleaned = url.strip()
        if problem := mcp_catalog.remote_https_problem(cleaned):
            raise ValueError(f"SPA can't open this link: {problem}.")
        if self._browser()(cleaned) is False:
            raise ValueError("Your browser did not open.")
        return {"opened": True}

    def reconnect_for_poll(self) -> None:
        with self._restart_lock:
            now = time.monotonic()
            if self._closing.is_set() or now < self._next_poll_restart:
                return
            self._next_poll_restart = now + 60
        self._trigger_start()

    def _change_poll_credentials(self, server: McpServerSettings) -> None:
        self._invalidate_read_grants(server.identity())
        self._mcp.change_poll_credentials(server)

    def _trigger_start(self) -> None:
        if self._on_start is not None:
            self._on_start()
        else:
            self.start()

    def _server(self, server_id: str) -> McpServerSettings:
        for s in self._get_settings().mcp_servers:
            if s.id == server_id:
                return s
        raise ValueError("Save this server first.")

    def _find_by_url(self, norm_url: str) -> McpServerSettings | None:
        for s in self._get_settings().mcp_servers:
            if s.url and not s.command and normalize_mcp_url(s.url) == norm_url:
                return s
        return None

    def _annotate_entry(
        self,
        entry: dict[str, Any],
        by_url: dict[str, McpServerSettings],
        active_by_url: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        norm = normalize_mcp_url(str(entry["url"]))
        configured = by_url.get(norm)
        active = active_by_url.get(norm)
        out = dict(entry)
        out["server_id"] = configured.id if configured is not None else None
        out["server_name"] = configured.name if configured is not None else None
        out["enabled"] = bool(configured.enabled) if configured is not None else False
        out["signed_in"] = (
            self._mcp.token_storage(configured).signed_in() if configured is not None else False
        )
        out["has_app_secret"] = configured is not None and self._has_app_secret(configured)
        out["connect_id"] = active["connect_id"] if active is not None else None
        out["tool_count"] = 0
        out["detail"] = ""

        if active is not None:
            out["state"] = active["state"]
        elif entry.get("auth_mode") == "unsupported" and configured is None:
            out["state"] = "unsupported"
        elif configured is None:
            out["state"] = "available"
        elif not configured.enabled:
            out["state"] = "off"
        else:
            status = self._mcp.status.get(configured.name)
            if status is None:
                out["state"] = "connecting"
            else:
                out["state"] = str(status.get("state") or "off")
                out["tool_count"] = int(status.get("tools") or 0)
                if status.get("detail"):
                    out["detail"] = self._get_secrets().mask(str(status["detail"]))[:300]
        return out

    def _has_app_secret(self, server: McpServerSettings) -> bool:
        return self._get_secrets().get(mcp_oauth.app_secret_key(server.id)) is not None

    def catalog(self) -> dict[str, Any]:
        """Return the bundled offline MCP catalog annotated with live connection status."""
        bundled = self._get_catalog()
        with self._access_lock:
            by_url = {
                normalize_mcp_url(s.url): s
                for s in self._get_settings().mcp_servers
                if s.url and not s.command
            }
        with self._connect_lock:
            active_by_url = {k: dict(v) for k, v in self._active_connects.items()}
        return {
            "categories": [c.to_dict() for c in bundled.categories],
            "servers": [
                self._annotate_entry(e.to_dict(), by_url, active_by_url) for e in bundled.entries
            ],
        }

    def registry_search(self, query: str) -> dict[str, Any]:
        """Search the official MCP Registry (only called when the user explicitly clicks Search)."""
        cleaned = str(query or "").strip()
        self._audit.write("mcp_registry_searched", query=cleaned[:80], by="user")
        raw_results = self._search_registry(cleaned)
        with self._access_lock:
            by_url = {
                normalize_mcp_url(s.url): s
                for s in self._get_settings().mcp_servers
                if s.url and not s.command
            }
        with self._connect_lock:
            active_by_url = {k: dict(v) for k, v in self._active_connects.items()}
        return {
            "query": cleaned,
            "registry": mcp_catalog.REGISTRY_BASE_URL,
            "servers": [self._annotate_entry(item, by_url, active_by_url) for item in raw_results],
        }

    def _connection_state(
        self, server: McpServerSettings | None
    ) -> tuple[dict[str, Any], str] | None:
        """Snapshot the target and credential revision without retaining any secrets."""
        if server is None:
            return None
        return _server_to_dict(server), self._mcp.credential_generation(server)

    def connect(self, params: dict[str, Any]) -> dict[str, Any]:
        """Atomically connect a marketplace or registry MCP server (ADR-0068).

        Cancel, refusal, timeout, or connection errors leave no half-added server, secret, or token.
        Connecting a server whose URL is already configured reconnects it without duplicating.
        """
        if self._apply_settings is None:
            raise ValueError("Settings cannot be updated right now.")

        catalog_id = str(params.get("catalog_id") or "").strip() or None
        if catalog_id is not None:
            entry = self._get_catalog().by_id().get(catalog_id)
            if entry is None:
                raise ValueError(f"Unknown marketplace server '{catalog_id}'.")
            if entry.auth_mode == "unsupported":
                raise ValueError(
                    entry.unsupported_reason
                    or "This server does not support one-click Connect yet."
                )
            url = entry.url
            desired_name = entry.name
            auth_mode = entry.auth_mode
            key_header = entry.key_header
            key_prefix = entry.key_prefix
        else:
            entry = None
            url = str(params.get("url") or "").strip()
            desired_name = str(params.get("name") or "").strip() or url_host(url) or "server"
            auth_mode = str(params.get("auth_mode") or "oauth").strip()
            key_header = str(params.get("key_header") or "Authorization").strip()
            key_prefix = str(params.get("key_prefix") or "")

        if auth_mode not in _CONNECT_MODES:
            raise ValueError(f"Unsupported connection mode '{auth_mode}'.")
        if problem := mcp_url_problem(url):
            raise ValueError(problem)

        headers: dict[str, str] = {}
        typed: list[str] = []  # what the user pasted, to keep out of error texts
        if auth_mode == "api_key":
            wanted = [(key_header, key_prefix, "secret")]
            if entry is not None and entry.second_key_header:
                wanted.append((entry.second_key_header, entry.second_key_prefix, "second_secret"))
            for header, prefix, name in wanted:
                value, raw = _header_value(params.get(name), header, prefix)
                headers[header] = value
                typed += [value, raw]

        norm_url = normalize_mcp_url(url)
        host = url_host(url)
        with self._access_lock:
            existing = self._find_by_url(norm_url)
            expected = self._connection_state(existing)
            if existing is not None:
                candidate_id = existing.id
                candidate_name = existing.name
            else:
                candidate_id = "s-" + uuid.uuid4().hex[:12]
                candidate_name = _unique_server_name(desired_name, self._get_settings().mcp_servers)

        candidate = McpServerSettings(
            id=candidate_id,
            name=candidate_name,
            url=url,
            enabled=True,
            trusted_for_auto=False,
            header_keys=list(headers),
            auth=auth_mode if auth_mode != "api_key" else "none",
        )
        app_secret = ""
        if auth_mode == "oauth" and existing is not None and existing.auth == "oauth":
            candidate.scopes = list(existing.scopes)
        elif auth_mode in OWN_CLIENT_AUTH:
            candidate = self._with_app(candidate, params, existing, entry)
            app_secret = self._app_secret_for(params, candidate, existing, entry)
            typed.append(app_secret)

        browser = auth_mode in _BROWSER_SIGN_IN
        initial_state = "waiting" if browser else "connecting"
        with self._connect_lock:
            active = self._active_connects.get(norm_url)
            if active is not None:
                return {
                    "started": False,
                    "already_waiting": True,
                    "connect_id": active["connect_id"],
                    "state": active["state"],
                    "url": url,
                }
            connect_id = uuid.uuid4().hex[:12]
            cancel = threading.Event()
            self._active_connects[norm_url] = {
                "connect_id": connect_id,
                "url": url,
                "catalog_id": catalog_id,
                "server_id": existing.id if existing is not None else None,
                "name": candidate_name,
                "state": initial_state,
                "cancel": cancel,
            }

        self._audit.write(
            "mcp_connect_started",
            server=candidate_name,
            host=host,
            mode=auth_mode,
            by="user",
        )

        def _emit_progress(
            state: str, *, server_id: str | None = None, name: str | None = None, detail: str = ""
        ) -> None:
            payload: dict[str, Any] = {
                "connect_id": connect_id,
                "catalog_id": catalog_id,
                "url": url,
                "host": host,
                "name": name or candidate_name,
                "state": state,
            }
            if server_id:
                payload["server_id"] = server_id
            if detail:
                payload["detail"] = detail
            self._emit("mcp.connect", payload)

        def run() -> None:
            _emit_progress(initial_state, server_id=existing.id if existing is not None else None)
            try:
                credentials = {f"header/{key}": value for key, value in headers.items()}
                server = candidate
                final_mode = auth_mode
                if auth_mode in ("oauth", *OWN_CLIENT_AUTH):
                    staging_store = SecretStore()
                    if app_secret:
                        staging_store.set(mcp_oauth.app_secret_key(candidate.id), app_secret)
                        credentials["app/secret"] = app_secret
                    staging_storage = mcp_oauth.SecretTokenStorage(
                        staging_store, candidate.id, candidate.identity()
                    )
                    self._mcp.sign_in(
                        candidate,
                        self._browser(),
                        storage=staging_storage,
                        headers={},
                        timeout=self._sign_in_timeout,
                        cancel=cancel,
                    )
                    staged = _signed_in_entries(staging_store, candidate.id, candidate.identity())
                    if auth_mode == "oauth" and "tokens" not in staged:
                        # The server answered without asking for a sign-in.
                        final_mode, server = "none", replace(candidate, auth="none", scopes=[])
                    else:
                        prefix = f"oauth/{candidate.identity()}/"
                        credentials.update({prefix + name: v for name, v in staged.items()})
                else:
                    self._mcp.verify_http(
                        url,
                        headers,
                        timeout=min(self._sign_in_timeout, 20.0),
                        cancel=cancel,
                    )

                final_server = self._commit_connected_server(
                    expected=expected,
                    norm_url=norm_url,
                    desired_name=desired_name,
                    server=server,
                    credentials=credentials,
                    cancel=cancel,
                )
            except mcp_oauth.SignInCancelled:
                self._audit.write("mcp_connect_cancelled", server=candidate_name, host=host)
                _emit_progress("cancelled", detail="Sign-in was cancelled.")
                return
            except Exception as exc:
                detail = _mask_extra(self._get_secrets().mask(str(exc)), tuple(typed))[:300]
                detail = detail or "Could not connect to this server."
                self._audit.write(
                    "mcp_connect_failed", server=candidate_name, host=host, error=detail
                )
                _emit_progress("failed", detail=detail)
                return
            finally:
                with self._connect_lock:
                    cur = self._active_connects.get(norm_url)
                    if cur is not None and cur["connect_id"] == connect_id:
                        self._active_connects.pop(norm_url, None)

            self._audit.write(
                "mcp_connected",
                server=final_server.name,
                host=final_server.host(),
                mode=final_mode,
                by="user",
            )
            _emit_progress("done", server_id=final_server.id, name=final_server.name)

        threading.Thread(target=run, daemon=True).start()
        return {"started": True, "connect_id": connect_id, "state": initial_state, "url": url}

    def _with_app(
        self,
        candidate: McpServerSettings,
        params: dict[str, Any],
        existing: McpServerSettings | None,
        entry: mcp_catalog.CatalogEntry | None,
    ) -> McpServerSettings:
        """The candidate with the user's own app: what they typed, else what this server has,
        else what the marketplace entry says."""
        saved = existing if existing is not None and existing.auth == candidate.auth else None

        def chosen(name: str) -> Any:
            for value in (
                params.get(name),
                getattr(saved, name, None),
                getattr(entry, name, None),
            ):
                if value not in (None, ""):
                    return value
            return None

        scopes = chosen("scopes")
        scopes = [] if scopes is None else scopes
        app = replace(
            candidate,
            client_id=str(chosen("client_id") or ""),
            issuer=str(chosen("issuer") or ""),
            redirect_host=chosen("redirect_host") or "127.0.0.1",
            scopes=list(scopes) if isinstance(scopes, list | tuple) else [],
        )
        if not isinstance(scopes, list | tuple) or set(app.scopes) != {
            str(name).strip() for name in scopes
        }:
            raise ValueError("Each permission is one word without spaces or quotes.")
        if not app.client_id:
            raise ValueError("Enter the client ID of your app first.")
        if not app.issuer:
            raise ValueError("Look up the server's sign-in server first.")
        return app

    def _app_secret_for(
        self,
        params: dict[str, Any],
        app: McpServerSettings,
        existing: McpServerSettings | None,
        entry: mcp_catalog.CatalogEntry | None,
    ) -> str:
        """The client secret for this connection: the pasted one, or the saved one while the
        address, client ID and sign-in server are the same."""
        secret = str(params.get("secret") or "").strip()
        if secret:
            if problem := _secret_problem(secret):
                raise ValueError(problem)
        elif existing is not None and (
            normalize_mcp_url(existing.url),
            existing.client_id,
            existing.issuer,
        ) == (normalize_mcp_url(app.url), app.client_id, app.issuer):
            secret = self._get_secrets().get(mcp_oauth.app_secret_key(existing.id)) or ""
        if not secret and (app.auth == "service" or (entry is not None and entry.needs_secret)):
            raise ValueError("Paste the client secret of your app first.")
        return secret

    def _commit_connected_server(
        self,
        *,
        expected: tuple[dict[str, Any], str] | None,
        norm_url: str,
        desired_name: str,
        server: McpServerSettings,
        credentials: dict[str, str],
        cancel: threading.Event,
    ) -> McpServerSettings:
        """Atomically persist a verified server and its credentials into Settings + SecretStore."""
        apply_settings = self._apply_settings
        if apply_settings is None:
            raise ValueError("Settings cannot be updated right now.")
        with self._access_lock:
            if cancel.is_set() or self._closing.is_set():
                raise mcp_oauth.SignInCancelled("Connection was cancelled.")

            current = self._get_settings()
            data = current.to_dict()
            servers_list: list[dict[str, Any]] = list(data.get("mcp_servers", []))
            existing_idx: int | None = None
            existing_server: McpServerSettings | None = None
            for idx, saved in enumerate(current.mcp_servers):
                if saved.url and not saved.command and normalize_mcp_url(saved.url) == norm_url:
                    existing_idx = idx
                    existing_server = saved
                    break

            # A browser consent flow can outlive a manual edit, removal or sign-out.
            if self._connection_state(existing_server) != expected:
                raise ValueError("This server changed during connection. Review it and try again.")
            # Only headers verified by this connection attempt are sent afterwards.
            if existing_server is not None and existing_idx is not None:
                final_server = replace(server, name=existing_server.name)
                servers_list[existing_idx] = _server_to_dict(final_server)
            else:
                unique_name = _unique_server_name(desired_name, current.mcp_servers)
                final_server = replace(server, name=unique_name)
                servers_list.append(_server_to_dict(final_server))

            data["mcp_servers"] = servers_list
            new_settings = Settings.from_dict(data)
            if existing_server is not None and final_server.auth in _BROWSER_SIGN_IN:
                # A new sign-in may be another account: what was allowed before ends.
                end_permissions(new_settings, {existing_server.identity(), final_server.identity()})

            if cancel.is_set() or self._closing.is_set():
                raise mcp_oauth.SignInCancelled("Connection was cancelled.")
            apply_settings(new_settings, mcp_credentials=(final_server.id, credentials))
            return final_server

    def cancel_connect(
        self,
        *,
        connect_id: str | None = None,
        url: str | None = None,
        server_id: str | None = None,
    ) -> dict[str, Any]:
        """Cancel an in-flight OAuth sign-in or connection attempt."""
        norm = normalize_mcp_url(url) if url else ""
        cancelled = False
        with self._connect_lock:
            for key, entry in list(self._active_connects.items()):
                # Never let a stale Cancel fall through to a newer attempt at the same URL.
                if connect_id:
                    matches = entry["connect_id"] == connect_id
                else:
                    matches = bool(
                        (norm and key == norm)
                        or (server_id and entry.get("server_id") == server_id)
                    )
                if matches:
                    entry["cancel"].set()
                    cancelled = True
        return {"cancelled": cancelled}

    def disconnect(self, server_id: str) -> dict[str, Any]:
        """Disconnect and remove a configured MCP server along with its stored secrets."""
        if self._apply_settings is None:
            raise ValueError("Settings cannot be updated right now.")
        with self._access_lock:
            server = self._server(server_id)
            self.cancel_connect(server_id=server.id, url=server.url or None)
            current = self._get_settings()
            data = current.to_dict()
            data["mcp_servers"] = [
                item for item in data.get("mcp_servers", []) if item.get("id") != server.id
            ]
            self._apply_settings(Settings.from_dict(data))
        self._audit.write("mcp_disconnected", server=server.name, host=server.host(), by="user")
        return {"disconnected": True, "server_id": server.id}

    def secrets_summary(self) -> dict[str, Any]:
        """Which keys have a value and which servers are signed in; never the values."""
        out: dict[str, Any] = {}
        secrets = self._get_secrets()
        for s in self._get_settings().mcp_servers:
            names = secrets.names(f"mcp/{s.id}/")
            out[s.id] = {
                "env": [n[4:] for n in names if n.startswith("env/")],
                "header": [n[7:] for n in names if n.startswith("header/")],
                "signed_in": self._mcp.token_storage(s).signed_in(),
                "has_app_secret": self._has_app_secret(s),
            }
        return out

    def auth_server(self, url: str) -> dict[str, Any]:
        """Finds the sign-in server of the server at ``url``, to set up the user's own app."""
        url = url.strip()
        if problem := mcp_url_problem(url):
            raise ValueError(problem)
        self._audit.write("mcp_auth_server_looked_up", host=url_host(url), by="user")
        try:
            return self._mcp.auth_server(url)
        except mcp_oauth.SignInFailed as exc:
            raise ValueError(str(exc)) from None

    def set_app_secret(self, server_id: str, secret: str) -> None:
        secret = secret.strip()
        if problem := _secret_problem(secret):
            raise ValueError(problem)
        with self._access_lock:
            server = self._server(server_id)
            if server.auth not in OWN_CLIENT_AUTH:
                raise ValueError("This server does not use your own app.")
            secrets = self._get_secrets()
            path = mcp_oauth.app_secret_key(server.id)
            if secrets.get(path) != secret:
                self._change_poll_credentials(server)
                secrets.set(path, secret)
        self._audit.write("mcp_app_secret_set", server=server.name, by="user")
        if server.enabled:
            self._trigger_start()

    def delete_app_secret(self, server_id: str) -> None:
        with self._access_lock:
            server = self._server(server_id)
            if self._has_app_secret(server):
                self._change_poll_credentials(server)
                self._get_secrets().delete(mcp_oauth.app_secret_key(server.id))
        self._audit.write("mcp_app_secret_deleted", server=server.name, by="user")
        if server.enabled:
            self._trigger_start()

    def set_secret(self, server_id: str, kind: str, key: str, value: str) -> None:
        problem = secret_key_problem(kind, key, value)
        if problem:
            raise ValueError(problem)
        with self._access_lock:
            server = self._server(server_id)
            secrets = self._get_secrets()
            path = f"mcp/{server.id}/{kind}/{key}"
            if value != secrets.get(path) and key in (
                server.env_keys if kind == "env" else server.header_keys
            ):
                self._change_poll_credentials(server)
            secrets.set(path, value)
        self._audit.write("mcp_secret_set", server=server.name, secret=kind, key=key, by="user")
        if server.enabled and key in (server.env_keys if kind == "env" else server.header_keys):
            self._trigger_start()

    def delete_secret(self, server_id: str, kind: str, key: str) -> None:
        with self._access_lock:
            server = self._server(server_id)
            secrets = self._get_secrets()
            path = f"mcp/{server.id}/{kind}/{key}"
            if secrets.get(path) is not None:
                self._change_poll_credentials(server)
            secrets.delete(path)
        self._audit.write("mcp_secret_deleted", server=server.name, secret=kind, key=key, by="user")
        if server.enabled:
            self._trigger_start()

    def sign_in(self, server_id: str) -> dict[str, Any]:
        """Start a sign-in the way the server is set up; progress arrives via ``mcp.sign_in``."""
        with self._access_lock:
            server = self._server(server_id)
            expected = self._connection_state(server)
            # Bind headers to this URL before releasing the settings lock. A later
            # edit must never supply new credentials to the old destination.
            headers = self._mcp.headers(server)
            app_secret = self._get_secrets().get(mcp_oauth.app_secret_key(server.id))
            norm_url = normalize_mcp_url(server.url) if server.url else server.id
        with self._connect_lock:
            active = self._active_connects.get(norm_url)
            if active is not None:
                return {
                    "started": False,
                    "already_waiting": True,
                    "connect_id": active["connect_id"],
                }
            connect_id = uuid.uuid4().hex[:12]
            cancel = threading.Event()
            self._active_connects[norm_url] = {
                "connect_id": connect_id,
                "url": server.url,
                "catalog_id": None,
                "server_id": server.id,
                "name": server.name,
                "state": "waiting",
                "cancel": cancel,
            }
        self._audit.write("mcp_sign_in_started", server=server.name, host=server.host(), by="user")

        def run() -> None:
            self._emit(
                "mcp.sign_in",
                {
                    "server": server.name,
                    "server_id": server.id,
                    "connect_id": connect_id,
                    "state": "waiting",
                },
            )
            try:
                staging_store = SecretStore()
                if app_secret and server.auth in OWN_CLIENT_AUTH:
                    staging_store.set(mcp_oauth.app_secret_key(server.id), app_secret)
                staging_storage = mcp_oauth.SecretTokenStorage(
                    staging_store, server.id, server.identity()
                )
                self._mcp.sign_in(
                    server,
                    self._browser(),
                    storage=staging_storage,
                    headers=headers,
                    timeout=self._sign_in_timeout,
                    cancel=cancel,
                )
                with self._access_lock:
                    if cancel.is_set() or self._closing.is_set():
                        raise mcp_oauth.SignInCancelled("Sign-in was cancelled.")
                    current = self._server(server.id)
                    if self._connection_state(current) != expected:
                        raise mcp_oauth.SignInFailed("Server settings changed while signing in.")
                    # A new sign-in may be another account: what was allowed ends before it
                    # is saved, so the two are never side by side.
                    if current.auth in _BROWSER_SIGN_IN and self._apply_settings is not None:
                        updated = Settings.from_dict(self._get_settings().to_dict())
                        if end_permissions(updated, {current.identity()}):
                            self._apply_settings(updated)
                    prefix = f"oauth/{current.identity()}/"
                    staged = _signed_in_entries(staging_store, current.id, current.identity())
                    credentials = {prefix + name: value for name, value in staged.items()}
                    self._get_secrets().commit_mcp(
                        current.id, credentials, reconnect=True, oauth_only=True
                    )
                    self._invalidate_read_grants(current.identity())
            except mcp_oauth.SignInCancelled:
                self._audit.write("mcp_sign_in_cancelled", server=server.name)
                self._emit(
                    "mcp.sign_in",
                    {
                        "server": server.name,
                        "server_id": server.id,
                        "connect_id": connect_id,
                        "state": "cancelled",
                        "detail": "Sign-in was cancelled.",
                    },
                )
                return
            except Exception as exc:
                detail = (
                    self._get_secrets().mask(str(exc))[:300]
                    if isinstance(exc, (mcp_oauth.SignInFailed, ValueError))
                    else "Could not finish sign-in or save credentials. Please try again."
                )
                self._audit.write("mcp_sign_in_failed", server=server.name, error=detail)
                self._emit(
                    "mcp.sign_in",
                    {
                        "server": server.name,
                        "server_id": server.id,
                        "connect_id": connect_id,
                        "state": "failed",
                        "detail": detail,
                    },
                )
                return
            finally:
                with self._connect_lock:
                    cur = self._active_connects.get(norm_url)
                    if cur is not None and cur["connect_id"] == connect_id:
                        self._active_connects.pop(norm_url, None)
            self._audit.write("mcp_signed_in", server=server.name)
            self._emit(
                "mcp.sign_in",
                {
                    "server": server.name,
                    "server_id": server.id,
                    "connect_id": connect_id,
                    "state": "done",
                },
            )
            self._trigger_start()

        threading.Thread(target=run, daemon=True).start()
        return {"started": True, "connect_id": connect_id}

    def sign_out(self, server_id: str) -> None:
        with self._access_lock:
            server = self._server(server_id)
            self._change_poll_credentials(server)
            self._mcp.token_storage(server).sign_out()
        self._audit.write("mcp_signed_out", server=server.name, by="user")
        self._trigger_start()

    def drop_unused_secrets(self, settings: Settings) -> None:
        """Delete secrets belonging to removed MCP servers."""
        secrets = self._get_secrets()
        keep = {s.id for s in settings.mcp_servers}
        for server_id in {name.partition("/")[0] for name in secrets.names("mcp/")}:
            if server_id not in keep:
                secrets.delete_prefix(f"mcp/{server_id}/")
        for server_id in set(secrets.names("mcp-poll/")) - keep:
            secrets.delete(f"mcp-poll/{server_id}")

    def reconcile_secrets_on_settings_change(
        self, old: Settings, new: Settings, *, connected_id: str | None = None
    ) -> None:
        """Remove credentials and grants invalidated by a settings change."""
        enabled = {server.identity() for server in new.mcp_servers if server.enabled}
        changed_tools = set(new.disabled_tools) - set(old.disabled_tools)
        for before_overrides, after_overrides in (
            (old.risk_overrides, new.risk_overrides),
            (old.tool_approvals, new.tool_approvals),
        ):
            changed_tools.update(
                key
                for key in before_overrides.keys() | after_overrides.keys()
                if before_overrides.get(key) != after_overrides.get(key)
            )
        self._invalidate_read_tools(changed_tools)
        for server in old.mcp_servers:
            if server.id == connected_id or server.identity() not in enabled:
                self._invalidate_read_grants(server.identity())
        secrets = self._get_secrets()
        previous = {server.id: server for server in old.mcp_servers}
        for server in new.mcp_servers:
            before = previous.get(server.id)
            if before is None or server.id == connected_id:
                continue
            if before.identity() != server.identity():
                elsewhere = (before.command, before.args, before.url, before.auth) != (
                    server.command,
                    server.args,
                    server.url,
                    server.auth,
                )
                for kind in ("oauth/", "env/", "header/") if elsewhere else ("oauth/",):
                    secrets.delete_prefix(f"mcp/{server.id}/{kind}")
                if not keeps_app_secret(before, server):
                    secrets.delete_prefix(f"mcp/{server.id}/app/")
                # A new generation: nothing started under the old one may write or poll.
                self._mcp.change_poll_credentials(server)
                if elsewhere:
                    continue
            if before.env_keys != server.env_keys or before.header_keys != server.header_keys:
                self._change_poll_credentials(server)
            for kind, attr in (("env", "env_keys"), ("header", "header_keys")):
                for key in set(getattr(before, attr)) - set(getattr(server, attr)):
                    secrets.delete(f"mcp/{server.id}/{kind}/{key}")
        self.drop_unused_secrets(new)

    def _managed_servers(self) -> tuple[list[ManagedServer], str | None]:
        """SPA's own managed MCP servers (cua-driver when computer use is enabled)."""
        if not self._get_settings().computer_use:
            return [], None
        exe = cua.find_driver()
        try:
            if exe is None:
                raise cua.CuaUnavailable("cua-driver is not installed.")
            driver = cua.CuaDriver(
                exe,
                vision=lambda: self._get_settings().for_agent().model.sees_images(),
                local_apps=lambda: self._get_settings().local_apps,
                foreground=lambda: self._get_settings().computer_foreground,
                on_hang=self.restart_computer,
                pointer=lambda event: (
                    self._emit("computer.pointer", event)
                    if self._get_settings().computer_pointer
                    else None
                ),
                browser=self._own_browser,
            )
            driver.ensure_private()
        except (cua.CuaUnavailable, OSError, subprocess.SubprocessError) as exc:
            return [], str(exc)[:300]
        self._audit.write("computer_use_started", driver=str(exe), telemetry="disabled")
        return [driver.server()], None

    def restart_computer(self) -> bool:
        """Restart cua-driver when a call hangs on a blocking dialog (ADR-0038)."""
        with self._lock:
            back = self._mcp.restart(cua.SERVER)
        self._audit.write("computer_use_restarted", reason="a call did not answer", ok=back)
        return back

    def start(self) -> None:
        def run() -> None:
            with self._lock:
                if self._closing.is_set():
                    return
                managed, error = self._managed_servers()
                self._mcp.start(self._get_settings().mcp_servers, managed)
                self._reconcile_read_grant_schemas()
                if error:
                    self._mcp.status[cua.SERVER] = {"state": "error", "detail": error}
                    self._emit("mcp.error", {"server": cua.SERVER, "detail": error})

        threading.Thread(target=run, daemon=True).start()

    def stop(self) -> None:
        with self._connect_lock:
            for entry in self._active_connects.values():
                entry["cancel"].set()
        with self._lock:
            self._mcp.stop()


def _server_to_dict(server: McpServerSettings) -> dict[str, Any]:
    return asdict(server)


def _header_value(pasted: Any, header: str, prefix: str) -> tuple[str, str]:
    """The header to send for a pasted API key, and the key as pasted."""
    raw = str(pasted or "").strip()
    if not raw:
        raise ValueError("Paste your API key or token first.")
    value = raw if not prefix or raw.lower().startswith(prefix.lower()) else f"{prefix}{raw}"
    if problem := secret_key_problem("header", header, value):
        raise ValueError(problem)
    return value, raw
