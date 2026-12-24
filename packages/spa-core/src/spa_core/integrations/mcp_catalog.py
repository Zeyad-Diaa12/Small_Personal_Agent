"""Bundled MCP marketplace catalog and opt-in official MCP Registry search (ADR-0068).

The bundled catalog lives as pure data in ``mcp_catalog.json`` and works completely offline.
The official MCP Registry (``registry.modelcontextprotocol.io``) is contacted only when the user
explicitly asks to search it, and every registry result is validated and bounded here before it
reaches the UI. Nothing from the catalog or registry ever enters the model's prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx2

from spa_core.config.mcp import (
    MAX_SCOPES,
    REDIRECT_HOSTS,
    SCOPE_NAME,
    mcp_url_problem,
)
from spa_core.shared.urls import is_loopback_url, url_host

CATALOG_PATH = Path(__file__).with_name("mcp_catalog.json")
REGISTRY_BASE_URL = "https://registry.modelcontextprotocol.io"
REGISTRY_TIMEOUT = 10.0
REGISTRY_MAX_BYTES = 512_000
REGISTRY_MAX_RESULTS = 25
REGISTRY_QUERY_MAX = 100
REGISTRY_QUERY_MIN = 3
MAX_URL_LEN = 256
MAX_NAME_LEN = 80
MAX_DESC_LEN = 240

AUTH_MODES = ("oauth", "api_key", "none", "own_app", "unsupported")
# Fields an entry may carry only in one mode.
_MODE_FIELDS = {
    "own_app": ("setup_url", "scopes", "redirect_host", "needs_secret", "notes"),
    "api_key": ("second_key_header", "second_key_label", "second_key_prefix"),
}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_TEMPLATE_RE = re.compile(r"\{[^}]*\}|\$\{[^}]*\}")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def normalize_mcp_url(url: str) -> str:
    """Canonical form for comparing MCP URLs (lowercase host, no default port or trailing /)."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return url.strip()
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not scheme or not host:
        return url.strip()
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    host_fmt = f"[{host}]" if ":" in host else host
    netloc = host_fmt if (port is None or default_port) else f"{host_fmt}:{port}"
    path = parts.path.rstrip("/") or ""
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def remote_https_problem(url: str) -> str | None:
    """Check that ``url`` is a remote ``https://`` URL without credentials or placeholders."""
    if not isinstance(url, str):
        return "URL must be a string"
    cleaned = url.strip()
    if not cleaned or len(cleaned) > MAX_URL_LEN:
        return "URL is empty or too long"
    if _CONTROL_RE.search(cleaned) or "\\" in cleaned or any(c.isspace() for c in cleaned):
        return "URL contains invalid characters"
    if _TEMPLATE_RE.search(cleaned):
        return "URL contains unresolved template placeholders"
    problem = mcp_url_problem(cleaned)
    if problem:
        return problem
    parts = urlsplit(cleaned)
    if parts.scheme != "https":
        return "marketplace servers must use https://"
    # A final DNS dot does not change the destination, even with an explicit port.
    host = parts.hostname or ""
    if is_loopback_url(f"https://{host.rstrip('.')}" if host.endswith(".") else cleaned):
        return "marketplace servers must be remote https:// addresses"
    return None


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = _CONTROL_RE.sub(" ", value).strip()
    return text[:limit].strip()


@dataclass(frozen=True)
class CatalogCategory:
    id: str
    label: str

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "label": self.label}


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    name: str
    category: str
    description: str
    url: str
    auth_mode: str
    source_url: str
    verified_at: str
    verification: str = "oauth_metadata"
    key_header: str = ""
    key_prefix: str = ""
    key_label: str = ""
    key_url: str = ""
    unsupported_reason: str = ""
    unverified: bool = False
    source: str = "bundled"
    # "own_app": where the user makes the app, and what it needs.
    setup_url: str = ""
    scopes: tuple[str, ...] = ()
    redirect_host: str = "127.0.0.1"
    needs_secret: bool = False
    notes: str = ""
    # "api_key": a second header some services want with the first.
    second_key_header: str = ""
    second_key_prefix: str = ""
    second_key_label: str = ""

    @property
    def host(self) -> str:
        return url_host(self.url)

    @property
    def normalized_url(self) -> str:
        return normalize_mcp_url(self.url)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "url": self.url,
            "host": self.host,
            "auth_mode": self.auth_mode,
            "source_url": self.source_url,
            "verified_at": self.verified_at,
            "verification": self.verification,
            "unverified": self.unverified,
            "source": self.source,
        }
        if self.auth_mode == "api_key":
            out["key_header"] = self.key_header
            out["key_prefix"] = self.key_prefix
            out["key_label"] = self.key_label
            out["key_url"] = self.key_url
            if self.second_key_header:
                out["second_key_header"] = self.second_key_header
                out["second_key_prefix"] = self.second_key_prefix
                out["second_key_label"] = self.second_key_label
        if self.auth_mode == "own_app":
            out["setup_url"] = self.setup_url
            out["scopes"] = list(self.scopes)
            out["redirect_host"] = self.redirect_host
            out["needs_secret"] = self.needs_secret
            out["notes"] = self.notes
        if self.auth_mode == "unsupported":
            out["unsupported_reason"] = self.unsupported_reason
        return out


@dataclass(frozen=True)
class BundledCatalog:
    categories: tuple[CatalogCategory, ...]
    entries: tuple[CatalogEntry, ...]

    def by_id(self) -> dict[str, CatalogEntry]:
        return {entry.id: entry for entry in self.entries}

    def by_normalized_url(self) -> dict[str, CatalogEntry]:
        return {entry.normalized_url: entry for entry in self.entries}


def _short_text(eid: str, raw: dict[str, Any], name: str, limit: int) -> str:
    value = raw.get(name, "")
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError(f"Catalog entry {eid} has invalid {name}")
    return value.strip()


def _mode_fields(eid: str, auth_mode: str, raw: dict[str, Any], key_header: str) -> dict[str, Any]:
    """The checked fields only an "own_app" or a two-key entry has."""
    if auth_mode == "own_app":
        setup_url = _short_text(eid, raw, "setup_url", MAX_URL_LEN)
        if problem := remote_https_problem(setup_url):
            raise ValueError(f"Catalog entry {eid} has invalid setup_url: {problem}")
        scopes = raw.get("scopes", [])
        if (
            not isinstance(scopes, list)
            or len(scopes) > MAX_SCOPES
            or not all(isinstance(s, str) and SCOPE_NAME.fullmatch(s) for s in scopes)
            or len(set(scopes)) != len(scopes)
        ):
            raise ValueError(f"Catalog entry {eid} has invalid scopes")
        redirect_host = raw.get("redirect_host", "127.0.0.1")
        needs_secret = raw.get("needs_secret", False)
        if redirect_host not in REDIRECT_HOSTS or not isinstance(needs_secret, bool):
            raise ValueError(f"Catalog entry {eid} has invalid redirect_host or needs_secret")
        return {
            "setup_url": setup_url,
            "scopes": tuple(scopes),
            "redirect_host": redirect_host,
            "needs_secret": needs_secret,
            "notes": _short_text(eid, raw, "notes", 500),
        }
    if auth_mode != "api_key" or not any(name in raw for name in _MODE_FIELDS["api_key"]):
        return {}
    header = _short_text(eid, raw, "second_key_header", 64)
    label = _short_text(eid, raw, "second_key_label", 100)
    prefix = raw.get("second_key_prefix", "")
    if (
        not _HEADER_RE.fullmatch(header)
        or header.lower() == key_header.lower()
        or not label
        or not isinstance(prefix, str)
        or len(prefix) > 32
        or any(c in prefix for c in "\r\n\0")
    ):
        raise ValueError(f"Catalog entry {eid} has an invalid second key header")
    return {"second_key_header": header, "second_key_label": label, "second_key_prefix": prefix}


def validate_catalog_data(data: Any) -> BundledCatalog:
    """Parse and strictly validate ``mcp_catalog.json``."""
    if not isinstance(data, dict):
        raise ValueError("MCP catalog root must be an object")
    raw_cats = data.get("categories")
    if not isinstance(raw_cats, list) or not raw_cats:
        raise ValueError("MCP catalog must define categories")
    categories: list[CatalogCategory] = []
    cat_ids: set[str] = set()
    for raw_cat in raw_cats:
        if not isinstance(raw_cat, dict):
            raise ValueError("Invalid category entry")
        cid = _clean_text(raw_cat.get("id"), 40)
        label = _clean_text(raw_cat.get("label"), 60)
        if not cid or not _ID_RE.fullmatch(cid) or not label:
            raise ValueError(f"Invalid category: {raw_cat!r}")
        if cid in cat_ids:
            raise ValueError(f"Duplicate category id: {cid}")
        cat_ids.add(cid)
        categories.append(CatalogCategory(id=cid, label=label))

    raw_servers = data.get("servers")
    if not isinstance(raw_servers, list) or not raw_servers:
        raise ValueError("MCP catalog must define servers")
    entries: list[CatalogEntry] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for raw in raw_servers:
        if not isinstance(raw, dict):
            raise ValueError("Invalid server entry")
        eid = _clean_text(raw.get("id"), 64)
        if not eid or not _ID_RE.fullmatch(eid):
            raise ValueError(f"Invalid catalog id: {raw.get('id')!r}")
        if eid in seen_ids:
            raise ValueError(f"Duplicate catalog id: {eid}")
        seen_ids.add(eid)

        name = _clean_text(raw.get("name"), MAX_NAME_LEN)
        category = _clean_text(raw.get("category"), 40)
        description = _clean_text(raw.get("description"), MAX_DESC_LEN)
        url = _clean_text(raw.get("url"), MAX_URL_LEN)
        auth_mode = raw.get("auth_mode")
        source_url = _clean_text(raw.get("source_url"), MAX_URL_LEN)
        verified_at = _clean_text(raw.get("verified_at"), 20)
        verification = _clean_text(raw.get("verification") or "oauth_metadata", 40)

        if not name or not description:
            raise ValueError(f"Catalog entry {eid} is missing name or description")
        if category not in cat_ids:
            raise ValueError(f"Catalog entry {eid} has unknown category {category!r}")
        if auth_mode not in AUTH_MODES:
            raise ValueError(f"Catalog entry {eid} has invalid auth_mode {auth_mode!r}")
        if problem := remote_https_problem(url):
            raise ValueError(f"Catalog entry {eid} has invalid url: {problem}")
        norm = normalize_mcp_url(url)
        if norm in seen_urls:
            raise ValueError(f"Duplicate catalog url: {url}")
        seen_urls.add(norm)
        if problem := remote_https_problem(source_url):
            raise ValueError(f"Catalog entry {eid} has invalid source_url: {problem}")
        if not _DATE_RE.fullmatch(verified_at):
            raise ValueError(f"Catalog entry {eid} has invalid verified_at date: {verified_at!r}")

        key_header = _clean_text(raw.get("key_header"), 64)
        key_prefix = (
            str(raw.get("key_prefix") or "") if isinstance(raw.get("key_prefix"), str) else ""
        )
        key_label = _clean_text(raw.get("key_label"), 100)
        key_url = _clean_text(raw.get("key_url"), MAX_URL_LEN)
        unsupported_reason = _clean_text(raw.get("unsupported_reason"), MAX_DESC_LEN)

        for mode, fields in _MODE_FIELDS.items():
            if auth_mode != mode and any(name in raw for name in fields):
                raise ValueError(f"Catalog entry {eid} has fields only {mode} entries take")
        extra = _mode_fields(eid, auth_mode, raw, key_header)

        if auth_mode == "api_key":
            if not _HEADER_RE.fullmatch(key_header):
                raise ValueError(f"Catalog entry {eid} has invalid key_header {key_header!r}")
            if not key_label:
                raise ValueError(f"Catalog entry {eid} is missing key_label")
            if problem := remote_https_problem(key_url):
                raise ValueError(f"Catalog entry {eid} has invalid key_url: {problem}")
            if len(key_prefix) > 32 or any(c in key_prefix for c in "\r\n\0"):
                raise ValueError(f"Catalog entry {eid} has invalid key_prefix")
        elif auth_mode == "unsupported" and not unsupported_reason:
            raise ValueError(f"Catalog entry {eid} is missing unsupported_reason")
        elif auth_mode == "own_app" and key_header:
            raise ValueError(f"Catalog entry {eid} has a key_header, which own_app never sends")

        entries.append(
            CatalogEntry(
                id=eid,
                name=name,
                category=category,
                description=description,
                url=url,
                auth_mode=auth_mode,
                source_url=source_url,
                verified_at=verified_at,
                verification=verification,
                key_header=key_header,
                key_prefix=key_prefix,
                key_label=key_label,
                key_url=key_url,
                unsupported_reason=unsupported_reason,
                **extra,
                unverified=False,
                source="bundled",
            )
        )
    return BundledCatalog(categories=tuple(categories), entries=tuple(entries))


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_PATH) -> BundledCatalog:
    """Load and validate the bundled curated catalog from disk (cached)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_catalog_data(raw)


def _registry_header_spec(headers: Any) -> tuple[str, str, str] | None:
    """Extract a single required secret header from a registry remote definition, if any."""
    if not isinstance(headers, list):
        return None
    required_secrets: list[dict[str, Any]] = []
    for item in headers:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not _HEADER_RE.fullmatch(name.strip()):
            continue
        if item.get("isSecret") is True or item.get("isRequired") is True:
            required_secrets.append(item)
    if len(required_secrets) != 1:
        return None
    item = required_secrets[0]
    header_name = str(item["name"]).strip()
    value_tmpl = str(item.get("value") or "")
    prefix = "Bearer " if value_tmpl.lower().startswith("bearer ") else ""
    label = _clean_text(item.get("description"), 100) or f"{header_name} value"
    return header_name, prefix, label


def parse_registry_response(
    payload: Any, *, limit: int = REGISTRY_MAX_RESULTS
) -> list[dict[str, Any]]:
    """Strictly validate and filter an official MCP Registry ``/v0.1/servers`` JSON response.

    Only remote ``streamable-http`` entries with valid ``https://`` non-loopback URLs (no
    credentials, no URL template placeholders, no stdio/npx/uvx/docker packages) are accepted.
    Every returned item is marked ``unverified: True``.
    """
    if not isinstance(payload, dict):
        raise ValueError("Registry response must be a JSON object")
    items = payload.get("servers")
    if not isinstance(items, list):
        raise ValueError("Registry response is missing a servers list")

    cap = max(1, min(int(limit), REGISTRY_MAX_RESULTS))
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for wrapper in items:
        if len(results) >= cap:
            break
        if not isinstance(wrapper, dict):
            continue
        meta = wrapper.get("_meta")
        if isinstance(meta, dict):
            official = meta.get("io.modelcontextprotocol.registry/official")
            if isinstance(official, dict):
                if official.get("status") not in (None, "active"):
                    continue
                if official.get("isLatest") is False:
                    continue
        server = wrapper.get("server") if isinstance(wrapper.get("server"), dict) else wrapper
        if not isinstance(server, dict):
            continue
        remotes = server.get("remotes")
        if not isinstance(remotes, list) or not remotes:
            continue

        chosen_remote: dict[str, Any] | None = None
        for remote in remotes:
            if not isinstance(remote, dict):
                continue
            if remote.get("type") != "streamable-http":
                continue
            url = remote.get("url")
            if not isinstance(url, str) or remote_https_problem(url) is not None:
                continue
            chosen_remote = remote
            break
        if chosen_remote is None:
            continue

        url = str(chosen_remote["url"]).strip()
        norm = normalize_mcp_url(url)
        if norm in seen_urls:
            continue
        seen_urls.add(norm)

        raw_name = _clean_text(server.get("title"), MAX_NAME_LEN) or _clean_text(
            server.get("name"), MAX_NAME_LEN
        )
        if not raw_name:
            continue
        description = _clean_text(server.get("description"), MAX_DESC_LEN) or (
            f"Remote MCP server at {url_host(url)}."
        )
        website = _clean_text(server.get("websiteUrl"), MAX_URL_LEN)
        if website and remote_https_problem(website) is not None:
            website = ""

        headers = chosen_remote.get("headers")
        key_spec = _registry_header_spec(headers)
        if isinstance(headers, list) and len(headers) > 1 and key_spec is None:
            # Multi-header custom auth cannot be entered in one key field cleanly.
            continue

        destination = json.dumps([url, key_spec], separators=(",", ":")).encode()
        entry: dict[str, Any] = {
            "id": f"registry-{hashlib.sha256(destination).hexdigest()}",
            "name": raw_name,
            "registry_name": _clean_text(server.get("name"), MAX_NAME_LEN),
            "category": "registry",
            "description": description,
            "url": url,
            "host": url_host(url),
            "auth_mode": "api_key" if key_spec is not None else "oauth",
            "source_url": website or f"{REGISTRY_BASE_URL}/v0.1/servers",
            "verified_at": "",
            "unverified": True,
            "source": "registry",
        }
        if key_spec is not None:
            entry["key_header"], entry["key_prefix"], entry["key_label"] = key_spec
            entry["key_url"] = website
        results.append(entry)
    return results


def search_registry(
    query: str,
    *,
    base_url: str = REGISTRY_BASE_URL,
    client: httpx2.Client | None = None,
    limit: int = REGISTRY_MAX_RESULTS,
) -> list[dict[str, Any]]:
    """Query the official MCP Registry for remote streamable-HTTP servers (opt-in only)."""
    cleaned = _clean_text(query, REGISTRY_QUERY_MAX)
    if len(cleaned) < REGISTRY_QUERY_MIN:
        raise ValueError(
            f"Enter at least {REGISTRY_QUERY_MIN} characters to search the MCP Registry."
        )
    if problem := mcp_url_problem(base_url):
        raise ValueError(f"Invalid registry address: {problem}")

    url = f"{base_url.rstrip('/')}/v0.1/servers"
    params = {"search": cleaned, "version": "latest", "limit": str(min(limit * 2, 50))}

    def _fetch(http: httpx2.Client) -> list[dict[str, Any]]:
        with http.stream(
            "GET",
            url,
            params=params,
            headers={"Accept": "application/json", "User-Agent": "SPA-MCP-Marketplace/1"},
        ) as resp:
            if resp.status_code != 200:
                raise ValueError(f"The MCP Registry returned HTTP {resp.status_code}.")
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > REGISTRY_MAX_BYTES:
                    raise ValueError("The MCP Registry response was larger than SPA allows.")
                chunks.append(chunk)
        try:
            payload = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("The MCP Registry returned unreadable data.") from exc
        return parse_registry_response(payload, limit=limit)

    if client is not None:
        return _fetch(client)
    with httpx2.Client(timeout=REGISTRY_TIMEOUT, follow_redirects=False) as http:
        return _fetch(http)
