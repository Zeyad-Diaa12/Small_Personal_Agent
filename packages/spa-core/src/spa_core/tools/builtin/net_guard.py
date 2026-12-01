"""Outgoing web requests that may only reach public addresses (no SSRF into the local network).

Every connection, including each redirect hop, resolves the host once, checks every address,
and then connects to the checked address itself. A DNS answer that changes between the check
and the connection (DNS rebinding) therefore cannot reach this computer or the local network.
TLS still verifies the certificate against the host name. System proxies are not used.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from spa_core.tools.base import ToolFailed

MAX_FETCH_BYTES = 1_000_000
USER_AGENT = "SPA/0.1 (local personal agent)"


def public_address(host: str, port: int) -> str:
    """One checked public address for ``host``; refuses if any address is not public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ToolFailed(f"Error: cannot resolve {host}") from exc
    addresses = [str(info[4][0]).split("%")[0] for info in infos]
    for a in addresses:
        ip = ipaddress.ip_address(a)
        if not ip.is_global or ip.is_multicast:
            raise ToolFailed(
                f"Error: {host} points to a local or private address; SPA only reaches public "
                "websites."
            )
    if not addresses:
        raise ToolFailed(f"Error: cannot resolve {host}")
    return addresses[0]


def check_public_url(url: str) -> None:
    """Only public http(s) hosts: never this computer or the local network (SSRF)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https URLs can be fetched.")
    public_address(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def _pinned_socket(host: str, port: int, timeout: Any, source: Any) -> socket.socket:
    sock = socket.create_connection((public_address(host, port), port), timeout, source)
    peer = ipaddress.ip_address(str(sock.getpeername()[0]).split("%")[0])
    if not peer.is_global:  # defence in depth: never talk to a non-public peer
        sock.close()
        raise ToolFailed(f"Error: {host} connected to a non-public address.")
    return sock


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = _pinned_socket(
            self.host, self.port, self.timeout, getattr(self, "source_address", None)
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        sock = _pinned_socket(
            self.host, self.port, self.timeout, getattr(self, "source_address", None)
        )
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)  # type: ignore[attr-defined]


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_PinnedHTTPConnection, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_PinnedHTTPSConnection, req, context=self._context)  # type: ignore[attr-defined]


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _PinnedHTTPHandler, _PinnedHTTPSHandler, _CheckedRedirects
)


@contextmanager
def public_open(url: str, timeout: float = 20) -> Iterator[http.client.HTTPResponse]:
    """Open a public http(s) URL; the response is closed when the block ends."""
    check_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            yield response
    except OSError as exc:
        raise ToolFailed(f"Error: could not fetch {url}: {exc}") from exc


def public_get(url: str) -> str:
    """The text of a public web page (at most ``MAX_FETCH_BYTES``)."""
    with public_open(url) as response:
        body = response.read(MAX_FETCH_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
    return body.decode(charset, errors="replace")
