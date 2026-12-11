"""Page watches (ADR-0060): one public page, checked without the model or SPA's browser.

A plain conditional GET (``ETag`` / ``If-Modified-Since``) through ``net_guard``: public
addresses only (each hop checked against SSRF), no cookies, no proxy, never SPA's browser
profile, at most 256 KB. The text is taken out with the standard HTML parser, leaving scripts
and styles out, and only its fingerprint and a short excerpt are kept.
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

from spa_core.services.sensors.base import (
    Reading,
    SensorError,
    TargetRefused,
    contains,
    excerpt,
    fingerprint,
)
from spa_core.shared.urls import redact
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin.net_guard import USER_AGENT, check_public_url, public_conditional_get

MAX_PAGE_BYTES = 256 * 1024
_SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "head"})
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Fetched:
    status: int
    headers: dict[str, str]
    body: bytes


Fetch = Callable[[str, dict[str, str], int], Fetched]


def public_fetch(url: str, headers: dict[str, str], limit: int) -> Fetched:
    """The real fetch: ``net_guard``'s checked, cookie-less conditional GET."""
    try:
        status, got, body = public_conditional_get(url, headers, limit=limit)
    except ToolFailed as exc:
        raise SensorError(str(exc)) from exc
    return Fetched(status, got, body)


def public_https(url: str) -> None:
    """The real URL rule: https to a public address only."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise TargetRefused("A page watch needs an https:// address.")
    try:
        check_public_url(url)
    except ToolFailed as exc:
        raise TargetRefused(str(exc).removeprefix("Error: ")) from exc


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def page_text(body: bytes, content_type: str) -> str:
    """The readable text of a page (HTML without scripts and styles), spaces collapsed."""
    charset = "utf-8"
    match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
    if match:
        charset = match.group(1)
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    if "html" in content_type.lower() or text.lstrip()[:1] == "<":
        parser = _Text()
        try:
            parser.feed(text)
            parser.close()
        except (AssertionError, ValueError):
            pass
        text = " ".join(parser.parts)
    return _SPACE.sub(" ", text).strip()


class PageSensor:
    kind = "page"

    def __init__(
        self, *, fetch: Fetch = public_fetch, url_rule: Callable[[str], None] = public_https
    ):
        """``fetch`` and ``url_rule`` are seams for tests on 127.0.0.1; the composition root
        always uses the public ones."""
        self._fetch = fetch
        self._url_rule = url_rule

    def url(self, target: dict[str, Any]) -> str:
        url = target.get("url")
        if not isinstance(url, str) or not url.strip():
            raise TargetRefused("A page watch needs the page's address.")
        url = url.strip()
        parts = urllib.parse.urlsplit(url)
        if parts.username or parts.password:
            raise TargetRefused("A page watch cannot carry a user name or password.")
        if redact(url) != url:
            raise TargetRefused("A page watch cannot carry sign-in secrets in its address.")
        return url

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        url = self.url(target)
        self._url_rule(url)
        needle = predicate.get("contains")
        if needle is not None and (not isinstance(needle, str) or len(needle) > 200):
            raise TargetRefused("The text to look for must be at most 200 characters.")

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        url = self.url(target)
        return {
            "kind": "page",
            "destination": urllib.parse.urlsplit(url).hostname or "",
            "url": redact(url),
            "method": "GET",
            "headers": {"User-Agent": USER_AGENT},
            "cookies": False,
            "browser_profile": False,
            "max_bytes": MAX_PAGE_BYTES,
        }

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        url = self.url(target)
        self._url_rule(url)  # again on every check: the name may point elsewhere now
        old = cursor if isinstance(cursor, dict) else {}
        headers: dict[str, str] = {"Accept-Encoding": "identity"}
        if isinstance(old.get("etag"), str):
            headers["If-None-Match"] = old["etag"]
        if isinstance(old.get("last_modified"), str):
            headers["If-Modified-Since"] = old["last_modified"]
        got = self._fetch(url, headers, MAX_PAGE_BYTES + 1)
        if got.status == 304:
            return Reading(changed=False, cursor=old)
        if not 200 <= got.status < 300:
            raise SensorError(f"The page answered {got.status}.")
        truncated = len(got.body) > MAX_PAGE_BYTES
        text = page_text(got.body[:MAX_PAGE_BYTES], got.headers.get("content-type", ""))
        found = contains(predicate, text)
        body_digest = hashlib.sha256(got.body).hexdigest()
        digest = fingerprint("page", text) if text else fingerprint("page-bytes", body_digest)
        new = {
            "etag": got.headers.get("etag"),
            "last_modified": got.headers.get("last-modified"),
            "fingerprint": digest,
            "found": found,
        }
        if "fingerprint" not in old:
            return Reading(changed=False, cursor=new)  # the baseline
        if digest == old.get("fingerprint") or not found:
            return Reading(changed=False, cursor=new)
        if predicate.get("contains") and old.get("found") is True:
            return Reading(changed=False, cursor=new)  # still there: told once already
        host = urllib.parse.urlsplit(url).hostname or url
        return Reading(
            changed=True,
            cursor=new,
            fingerprint=digest,
            title=f"{host} changed",
            summary=excerpt(text, predicate, 280),
            source_label=f"Page {host}",
            evidence={
                "url": redact(url),
                "excerpt": excerpt(text, predicate),
                "truncated": truncated,
            },
        )
