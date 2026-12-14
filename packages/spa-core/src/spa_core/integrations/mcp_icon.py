"""Best-effort icon discovery for connected MCP servers (ADR-0068, 2026-12-14 note).

Runs only after a user explicitly connects an MCP server — never while browsing the offline
catalog or searching the registry. Prefers MCP ``server_info.icons`` from the handshake, then
standard raster favicons on the connected server's own origin (and its immediate parent domain
when on a subdomain such as ``connect.example.dev``).

Only verified raster formats (PNG, ICO, JPEG, WebP, GIF — never SVG) up to 128 KiB are accepted,
and they are returned as ``data:`` URIs so the companion web view never performs external fetches.
"""

from __future__ import annotations

import base64
import ipaddress
import re
import socket
from collections.abc import Iterable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx2

MAX_ICON_BYTES = 128 * 1024
MAX_HTML_BYTES = 64 * 1024
ICON_TIMEOUT = httpx2.Timeout(4.0, connect=3.0)
MAX_REDIRECTS = 2

# Well-known multi-part public suffixes and shared hosting platforms where stripping a subdomain
# would jump to an unrelated host or platform homepage.
_SHARED_SUFFIXES = frozenset(
    {
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.jp",
        "co.nz",
        "co.kr",
        "co.in",
        "com.br",
        "com.mx",
        "com.sg",
        "com.tr",
        "github.io",
        "gitlab.io",
        "pages.dev",
        "workers.dev",
        "vercel.app",
        "netlify.app",
        "fly.dev",
        "onrender.com",
        "herokuapp.com",
        "appspot.com",
        "run.app",
        "cloudfunctions.net",
        "azurewebsites.net",
        "amazonaws.com",
        "ngrok.io",
        "ngrok-free.app",
        "trycloudflare.com",
    }
)

_RASTER_DATA_RE = re.compile(
    r"^data:(image/(?:png|jpeg|webp|gif|x-icon|vnd\.microsoft\.icon));base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))')


def detect_raster_mime(data: bytes) -> str | None:
    """Identify safe raster image formats strictly from magic bytes (never SVG)."""
    if len(data) < 6 or len(data) > MAX_ICON_BYTES:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def _encode_raster(data: bytes) -> str | None:
    mime = detect_raster_mime(data)
    if mime is None:
        return None
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _parse_data_icon(src: str) -> str | None:
    match = _RASTER_DATA_RE.match(src.strip())
    if not match:
        return None
    b64 = re.sub(r"\s+", "", match.group(2))
    if len(b64) > (MAX_ICON_BYTES * 4) // 3 + 16:
        return None
    try:
        raw = base64.b64decode(b64, validate=True)
    except ValueError:
        return None
    return _encode_raster(raw)


def _is_private_host(host: str) -> bool:
    low = host.strip().lower().rstrip(".")
    if not low or low == "localhost" or low.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(low)
        return not addr.is_global
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(low, None, type=socket.SOCK_STREAM)
    except OSError:
        return True
    if not infos:
        return True
    for info in infos:
        raw_ip = info[4][0]
        try:
            if not ipaddress.ip_address(raw_ip).is_global:
                return True
        except ValueError:
            return True
    return False


def _allowed_url(url: str, *, allow_loopback: bool = False) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").strip().lower()
    if not host:
        return False
    if parts.scheme == "https":
        if allow_loopback and host in ("127.0.0.1", "::1", "localhost"):
            return True
        return not _is_private_host(host)
    return allow_loopback and parts.scheme == "http" and host in ("127.0.0.1", "::1", "localhost")


def _origin(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _parent_origin(url: str) -> str | None:
    """For ``https://connect.example.dev/mcp``, return ``https://example.dev`` when safe."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    host = parts.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) < 3:
        return None
    parent = ".".join(labels[1:])
    if parent in _SHARED_SUFFIXES:
        return None
    return f"https://{parent}"


def _sorted_mcp_icons(server_info: Any) -> list[str]:
    """Return candidate icon sources from MCP ``server_info.icons``, best first."""
    icons = getattr(server_info, "icons", None)
    if not icons:
        return []
    ranked: list[tuple[int, str]] = []
    for item in icons:
        src = getattr(item, "src", None)
        if not isinstance(src, str) or not src.strip():
            continue
        mime = (getattr(item, "mime_type", None) or "").lower()
        if "svg" in mime or src.lower().split("?", 1)[0].endswith(".svg"):
            continue
        theme = (getattr(item, "theme", None) or "").lower()
        score = 0
        if theme == "light":
            score -= 2
        elif theme == "dark":
            score += 2
        if "png" in mime or src.lower().split("?", 1)[0].endswith(".png"):
            score -= 1
        ranked.append((score, src.strip()))
    ranked.sort(key=lambda pair: pair[0])
    return [src for _, src in ranked]


def _extract_html_icons(html_text: str, base_url: str) -> list[str]:
    """Extract raster icon hrefs from HTML ``<link rel='...icon...'>`` tags."""
    candidates: list[tuple[int, str]] = []
    for tag in _LINK_TAG_RE.findall(html_text):
        attrs: dict[str, str] = {}
        for name, q1, q2, bare in _ATTR_RE.findall(tag):
            attrs[name.lower()] = q1 or q2 or bare
        rel = attrs.get("rel", "").lower()
        href = attrs.get("href", "").strip()
        if not href or "icon" not in rel or "mask-icon" in rel:
            continue
        mime = attrs.get("type", "").lower()
        if "svg" in mime or href.lower().split("?", 1)[0].endswith(".svg"):
            continue
        resolved = urljoin(base_url, href)
        score = 0 if "apple-touch-icon" in rel else 1
        if "png" in mime or resolved.lower().split("?", 1)[0].endswith(".png"):
            score -= 1
        candidates.append((score, resolved))
    candidates.sort(key=lambda pair: pair[0])
    return [url for _, url in candidates]


async def _fetch_bytes(
    client: httpx2.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    allow_loopback: bool = False,
) -> bytes | None:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not _allowed_url(current, allow_loopback=allow_loopback):
            return None
        try:
            async with client.stream("GET", current, follow_redirects=False) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location", "").strip()
                    if not location:
                        return None
                    current = urljoin(current, location)
                    continue
                if resp.status_code != 200:
                    return None
                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        return None
                return bytes(buf)
        except Exception:
            return None
    return None


async def _try_icon_urls(
    client: httpx2.AsyncClient,
    urls: Iterable[str],
    *,
    seen: set[str],
    allow_loopback: bool = False,
) -> str | None:
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        raw = await _fetch_bytes(
            client, url, max_bytes=MAX_ICON_BYTES, allow_loopback=allow_loopback
        )
        if raw:
            encoded = _encode_raster(raw)
            if encoded:
                return encoded
    return None


async def fetch_server_icon(
    server_url: str,
    server_info: Any = None,
    *,
    allow_loopback: bool = False,
) -> str | None:
    """Resolve a connected MCP server's icon as a safe raster ``data:`` URI, or None."""
    mcp_icons = _sorted_mcp_icons(server_info)
    for src in mcp_icons:
        if src.lower().startswith("data:"):
            parsed = _parse_data_icon(src)
            if parsed:
                return parsed

    remote_mcp_icons = [src for src in mcp_icons if not src.lower().startswith("data:")]
    origins: list[str] = []
    website = getattr(server_info, "website_url", None)
    for raw_url in (server_url, website if isinstance(website, str) else ""):
        if not raw_url:
            continue
        orig = _origin(raw_url)
        if orig and orig not in origins:
            origins.append(orig)
        parent = _parent_origin(raw_url)
        if parent and parent not in origins:
            origins.append(parent)

    if not remote_mcp_icons and not origins:
        return None

    seen: set[str] = set()
    headers = {"Accept": "image/png,image/webp,image/jpeg,image/x-icon,image/gif,*/*;q=0.5"}
    async with httpx2.AsyncClient(timeout=ICON_TIMEOUT, headers=headers) as client:
        if remote_mcp_icons:
            found = await _try_icon_urls(
                client, remote_mcp_icons, seen=seen, allow_loopback=allow_loopback
            )
            if found:
                return found

        direct_urls = [
            f"{origin}{path}"
            for origin in origins
            for path in (
                "/apple-touch-icon.png",
                "/favicon-32x32.png",
                "/favicon.png",
                "/favicon.ico",
            )
        ]
        found = await _try_icon_urls(client, direct_urls, seen=seen, allow_loopback=allow_loopback)
        if found:
            return found

        # Last resort: check HTML <link rel="icon"> on the server's own origin(s).
        for origin in origins[:2]:
            page = await _fetch_bytes(
                client, f"{origin}/", max_bytes=MAX_HTML_BYTES, allow_loopback=allow_loopback
            )
            if not page:
                continue
            html_icons = _extract_html_icons(page.decode("utf-8", errors="ignore"), f"{origin}/")
            found = await _try_icon_urls(
                client, html_icons[:4], seen=seen, allow_loopback=allow_loopback
            )
            if found:
                return found
    return None
