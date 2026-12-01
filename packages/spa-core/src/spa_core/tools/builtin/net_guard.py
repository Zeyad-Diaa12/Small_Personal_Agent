"""Outgoing web requests that may only reach public addresses (no SSRF into the local network)."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
import urllib.request

from spa_core.tools.base import ToolFailed

MAX_FETCH_BYTES = 1_000_000


USER_AGENT = "SPA/0.1 (local personal agent)"


def check_public_url(url: str) -> None:
    """Only public http(s) hosts: never this computer or the local network (SSRF)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https URLs can be fetched.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ToolFailed(f"Error: cannot resolve {parsed.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise ToolFailed(
                f"Error: {parsed.hostname} points to a local or private address; SPA only "
                "fetches public websites."
            )


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_CheckedRedirects)


def public_get(url: str) -> str:
    check_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        with _OPENER.open(request, timeout=20) as response:
            body = response.read(MAX_FETCH_BYTES)
            charset = response.headers.get_content_charset() or "utf-8"
    except OSError as exc:
        raise ToolFailed(f"Error: could not fetch {url}: {exc}") from exc
    return body.decode(charset, errors="replace")
