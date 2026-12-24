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
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from spa_core.shared.urls import redact
from spa_core.tools.base import ErrorKind, ToolFailed

MAX_FETCH_BYTES = 1_000_000
USER_AGENT = "SPA/0.1 (local personal agent)"


def public_address(host: str, port: int) -> str:
    """One checked public address for ``host``; refuses if any address is not public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ToolFailed(f"Error: cannot resolve {host}", kind="EXTERNAL_RATE_OR_BLOCK") from exc
    addresses = [str(info[4][0]).split("%")[0] for info in infos]
    for a in addresses:
        ip = ipaddress.ip_address(a)
        if not ip.is_global or ip.is_multicast:
            raise ToolFailed(
                f"Error: {host} points to a local or private address; SPA only reaches public "
                "websites.",
                kind="PERMISSION_OR_LOCKED",
            )
    if not addresses:
        raise ToolFailed(f"Error: cannot resolve {host}", kind="EXTERNAL_RATE_OR_BLOCK")
    return addresses[0]


def check_public_url(url: str) -> None:
    """Only public http(s) hosts: never this computer or the local network (SSRF)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolFailed("Error: only http and https URLs can be fetched.", kind="INVALID_ARGS")
    public_address(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def _pinned_socket(host: str, port: int, timeout: Any, source: Any) -> socket.socket:
    sock = socket.create_connection((public_address(host, port), port), timeout, source)
    peer = ipaddress.ip_address(str(sock.getpeername()[0]).split("%")[0])
    if not peer.is_global:  # defence in depth: never talk to a non-public peer
        sock.close()
        raise ToolFailed(
            f"Error: {host} connected to a non-public address.", kind="PERMISSION_OR_LOCKED"
        )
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
    https_only = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        check_public_url(newurl)
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        if self.https_only and new.scheme.lower() != "https":
            raise ToolFailed(
                "Refused redirect from https to an unencrypted address.",
                kind="PERMISSION_OR_LOCKED",
            )
        next_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if next_req is not None and (old.scheme, old.netloc) != (new.scheme, new.netloc):
            for h in ("If-None-Match", "If-Modified-Since", "Cookie", "Authorization"):
                next_req.remove_header(h)
        return next_req


class _HttpsOnlyRedirects(_CheckedRedirects):
    https_only = True


_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _PinnedHTTPHandler, _PinnedHTTPSHandler, _CheckedRedirects
)
_WATCH_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _PinnedHTTPHandler, _PinnedHTTPSHandler, _HttpsOnlyRedirects
)


@contextmanager
def public_open(
    url: str, timeout: float = 20, *, read: bool = False
) -> Iterator[http.client.HTTPResponse]:
    """Open a public http(s) URL; the response is closed when the block ends. ``read`` says
    the caller only reads, so a short-lived failure may be tried again."""
    check_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    opener = _WATCH_OPENER if url.lower().startswith("https://") else _OPENER
    try:
        with opener.open(request, timeout=timeout) as response:
            yield response
    except OSError as exc:
        raise _fetch_failed(url, exc, read=read) from exc


def public_conditional_get(
    url: str, headers: dict[str, str], *, limit: int, timeout: float = 20
) -> tuple[int, dict[str, str], bytes]:
    """GET a public http(s) URL with extra request headers (``If-None-Match`` and the like).

    Returns ``(status, lower-case headers, at most limit bytes)``; a 304 comes back as its
    status instead of an error. No cookies are kept or sent and no proxy is used."""
    check_public_url(url)
    sent = {k: v for k, v in headers.items() if k.lower() not in ("cookie", "authorization")}
    request = urllib.request.Request(url, headers={**sent, "User-Agent": USER_AGENT})  # noqa: S310
    opener = _WATCH_OPENER if url.lower().startswith("https://") else _OPENER
    try:
        with opener.open(request, timeout=timeout) as response:
            got = {k.lower(): v for k, v in response.headers.items()}
            return int(response.status), got, response.read(limit)
    except urllib.error.HTTPError as exc:
        try:
            if exc.code == 304:
                return 304, {k.lower(): v for k, v in (exc.headers or {}).items()}, b""
        finally:
            exc.close()
        raise _fetch_failed(url, exc) from exc
    except OSError as exc:
        raise _fetch_failed(url, exc) from exc


def fetch_problem(url: str, exc: OSError) -> str:
    """What went wrong, said so the model moves on instead of spending steps on a site that
    refuses or is slow (2026-12-06)."""
    host = urllib.parse.urlsplit(url).hostname or url
    move_on = (
        f" Do not fetch {host} again in this task: use another result, or call research, which "
        "reads several pages at once."
    )
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return f"Error: {host} refused: too many requests from SPA right now.{move_on}"
    if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403):
        return f"Error: {host} refused to show this page to SPA (HTTP {exc.code}).{move_on}"
    if isinstance(exc, TimeoutError | socket.timeout) or "timed out" in str(exc):
        return f"Error: {host} did not answer in time.{move_on}"
    return f"Error: could not fetch {redact(url)}: {exc}"


def _fetch_failed(url: str, exc: OSError, *, read: bool = False) -> ToolFailed:
    """``fetch_problem`` with its kind. Only a read may be tried again, and only after a
    timeout, a dropped connection or a 5xx answer (ADR-0075)."""
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else 0
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    brief = isinstance(cause, TimeoutError | ConnectionResetError | ConnectionAbortedError)
    brief = brief or status == 408 or status >= 500
    # No answer at all; any other OSError is this computer's, such as the disk during a download.
    network = not status and isinstance(exc, urllib.error.URLError | ConnectionError | ssl.SSLError)
    kind: ErrorKind | None = None
    if status in (404, 410):
        kind = "NOT_FOUND"
    elif brief or network or status in (401, 403, 429):
        kind = "EXTERNAL_RATE_OR_BLOCK"
    return ToolFailed(
        fetch_problem(url, exc),
        kind=kind,
        retry="read" if read and brief else "no",
        target=urllib.parse.urlsplit(url).hostname or "",
    )


def public_get(url: str) -> str:
    """The text of a public web page (at most ``MAX_FETCH_BYTES``)."""
    with public_open(url, read=True) as response:
        body = response.read(MAX_FETCH_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
    return body.decode(charset, errors="replace")
