"""MCP server settings and secret/URL validators (ADR-0011, ADR-0031, ADR-0078)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from spa_core.shared.urls import is_loopback_url, url_host

MCP_AUTH = ("none", "oauth", "own_app", "service")
# Sign-ins with the user's own client: nothing is registered, and the secret is theirs.
OWN_CLIENT_AUTH = ("own_app", "service")
# The one local port every browser sign-in comes back to, so a vendor can be told it once.
CALLBACK_PORT = 43117
REDIRECT_HOSTS = ("127.0.0.1", "localhost")
_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,64}")
_SERVER_ID = re.compile(r"[A-Za-z0-9-]{1,40}")
MAX_SECRET_KEYS = 20
MAX_SECRET = 8192
MAX_SKILLS_ON = 100
MAX_SCOPES = 50
# One permission name, as OAuth writes it (RFC 6749 section 3.3).
SCOPE_NAME = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]{1,200}")


def clean_names(
    values: Any, pattern: re.Pattern[str], *, fold: bool = False, limit: int = MAX_SKILLS_ON
) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values if isinstance(values, list | tuple) else []:
        if isinstance(v, str) and pattern.fullmatch(v.strip()):
            key = v.strip()
            norm = key.lower() if fold else key
            if norm not in seen:
                seen.add(norm)
                out.append(key)
    return out[:limit]


@dataclass
class McpServerSettings:
    """One of the user's MCP servers (ADR-0011, ADR-0031): stdio command or streamable-HTTP URL."""

    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    enabled: bool = True
    trusted_for_auto: bool = False
    id: str = ""
    env_keys: list[str] = field(default_factory=list)
    header_keys: list[str] = field(default_factory=list)
    auth: str = "none"
    client_id: str = ""
    scopes: list[str] = field(default_factory=list)
    # Where the sign-in server is, fixed at setup: the client secret goes nowhere else.
    issuer: str = ""
    redirect_host: Literal["127.0.0.1", "localhost"] = "127.0.0.1"

    def __post_init__(self) -> None:
        self.trusted_for_auto = self.trusted_for_auto is True
        self.enabled = self.enabled is not False
        if not (isinstance(self.id, str) and _SERVER_ID.fullmatch(self.id)):
            self.id = "s-" + hashlib.sha256(str(self.name).encode()).hexdigest()[:12]
        self.env_keys = clean_names(self.env_keys, _ENV_KEY, limit=MAX_SECRET_KEYS)
        self.header_keys = clean_names(
            self.header_keys, _HEADER_NAME, fold=True, limit=MAX_SECRET_KEYS
        )
        if self.auth not in MCP_AUTH:
            self.auth = "none"
        client = self.client_id.strip() if isinstance(self.client_id, str) else ""
        self.client_id = client if len(client) <= 512 and client.isprintable() else ""
        self.scopes = clean_names(self.scopes, SCOPE_NAME, limit=MAX_SCOPES)
        issuer = self.issuer.strip() if isinstance(self.issuer, str) else ""
        self.issuer = issuer if issuer and mcp_url_problem(issuer) is None else ""
        if self.redirect_host not in REDIRECT_HOSTS:
            self.redirect_host = "127.0.0.1"

    def identity(self) -> str:
        """A change in where the server is, what it runs or how it signs in invalidates trust."""
        parts: list[Any] = [self.id, self.command, self.args, self.url, self.auth]
        # Added only when set, so servers saved before these fields keep their identity.
        signing = {
            "client_id": self.client_id,
            "scopes": sorted(self.scopes),
            "issuer": self.issuer,
            "redirect_host": self.redirect_host if self.redirect_host != "127.0.0.1" else "",
        }
        if chosen := {name: value for name, value in signing.items() if value}:
            parts.append(chosen)
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]

    def is_remote(self) -> bool:
        return bool(self.url) and not self.command and not is_loopback_url(self.url)

    def host(self) -> str:
        return url_host(self.url) if self.url and not self.command else ""


def secret_key_problem(kind: str, key: str, value: str) -> str | None:
    """Why this environment variable or header can't be saved, or None."""
    if kind not in ("env", "header"):
        return "unknown kind of secret"
    if not (_ENV_KEY if kind == "env" else _HEADER_NAME).fullmatch(key):
        return f"'{key[:40]}' is not a valid {'variable' if kind == 'env' else 'header'} name"
    if not value or len(value) > MAX_SECRET or any(c in value for c in "\r\n\0"):
        return "the value must be one line of at most 8192 characters"
    return None


def mcp_url_problem(url: str) -> str | None:
    """Why SPA won't connect to this MCP server URL, or None (ADR-0031)."""
    try:
        parts = urlsplit(url.strip())
        # urlsplit defers numeric and range validation until the port is read.
        if parts.port == 0:
            return "use a port from 1 to 65535"
    except ValueError:
        return "this is not a valid URL"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "use an http:// or https:// address"
    if parts.username is not None or parts.password is not None:
        return "don't put a user name or password in the URL; add them as headers instead"
    if parts.scheme == "http" and not is_loopback_url(url):
        return f"{parts.hostname} is not this computer, so its address must start with https://"
    return None
