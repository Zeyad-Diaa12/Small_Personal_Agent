"""Page watches (ADR-0060): one public page, checked without the model or SPA's browser.

A plain conditional GET (``ETag`` / ``If-Modified-Since``) through ``net_guard``: public
addresses only (each hop checked against SSRF), no cookies, no proxy, never SPA's browser
profile, at most 256 KB. The text is taken out with the standard HTML parser, leaving scripts
and styles out, and only fingerprints of its lines and a short excerpt are kept.

What is reported is the lines added since the last check, in the part of the page after the
optional ``predicate.anchor`` text (up to ``predicate.anchor_end``), with dates, times and
"5 minutes ago" taken out first when ``predicate.ignore_noise`` is set. A page that builds its
content with JavaScript shows a plain check only an empty shell: that is said plainly rather
than reported as a change.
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
    diff_lines,
    excerpt,
    fingerprint,
    line_hash,
    text_lines,
)
from spa_core.shared.urls import redact
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin.net_guard import USER_AGENT, check_public_url, public_conditional_get

MAX_PAGE_BYTES = 256 * 1024
MAX_ANCHORED_CHARS = 8000  # the watched region after an anchor, when no end is given
MAX_SHOWN = 10
_SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "head"})
# Tags that start a new line of text; inline ones (b, a, span, td…) keep a line together.
_BLOCKS = frozenset(
    {
        "address", "article", "aside", "blockquote", "br", "dd", "details", "div", "dl",
        "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
        "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "option", "p", "pre",
        "section", "summary", "table", "tbody", "thead", "tfoot", "tr", "ul",
    }
)  # fmt: skip
_SPACE = re.compile(r"\s+")
# What changes on every load without anything new: clocks, dates, "5 minutes ago".
_NOISE = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
               r"(?:Z|[+-]\d{2}:?\d{2})?)?\b"),
    re.compile(r"\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b"),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?", re.IGNORECASE),
    re.compile(
        r"\b\d+\s*(?:sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?|months?|years?)"
        r"\s+ago\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:just now|yesterday|today)\b", re.IGNORECASE),
)  # fmt: skip
# Signs that the HTML is only a shell a script fills in.
_SHELL_PHRASES = (
    "enable javascript",
    "javascript is required",
    "javascript is disabled",
    "requires javascript",
    "turn on javascript",
    "you need to enable javascript",
)
_SHELL_ROOTS = re.compile(
    r"<div[^>]+id=[\"'](?:root|app|__next|__nuxt|svelte|main-app)[\"'][^>]*>\s*</div>",
    re.IGNORECASE,
)
SHELL_TEXT_CHARS = 200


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
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED and self._skip:
            self._skip -= 1
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _decode(body: bytes, content_type: str) -> str:
    charset = "utf-8"
    match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
    if match:
        charset = match.group(1)
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _is_html(text: str, content_type: str) -> bool:
    return "html" in content_type.lower() or text.lstrip()[:1] == "<"


def _raw_text(text: str, content_type: str) -> str:
    """The page's text with line breaks where blocks start and end (not yet normalized)."""
    if not _is_html(text, content_type):
        return text
    parser = _Text()
    try:
        parser.feed(text)
        parser.close()
    except (AssertionError, ValueError):
        pass
    return " ".join(parser.parts)


def page_text(body: bytes, content_type: str) -> str:
    """The readable text of a page (HTML without scripts and styles), spaces collapsed."""
    return _SPACE.sub(" ", _raw_text(_decode(body, content_type), content_type)).strip()


def page_lines(body: bytes, content_type: str) -> list[str]:
    """The readable text of a page as normalized, non-empty lines (one per block)."""
    return text_lines(_raw_text(_decode(body, content_type), content_type))


def strip_noise(line: str) -> str:
    """``line`` without dates, clock times and relative times, spaces collapsed."""
    for pattern in _NOISE:
        line = pattern.sub(" ", line)
    return _SPACE.sub(" ", line).strip()


def looks_like_shell(body: bytes, content_type: str, text: str) -> bool:
    """Whether the page is an empty shell that a script fills in (little text, shell signs)."""
    if len(text) >= SHELL_TEXT_CHARS:
        return False
    raw = _decode(body, content_type)
    if not _is_html(raw, content_type):
        return False
    lowered = raw.casefold()
    if not text and ("<script" in lowered or "<noscript" in lowered):
        return True
    folded = text.casefold()
    return (
        any(p in folded or p in lowered for p in _SHELL_PHRASES)
        or _SHELL_ROOTS.search(raw) is not None
    )


def _slice_from(line: str, needle: str) -> str:
    """Return ``line`` from the first case-insensitive match of ``needle``, safe for Unicode."""
    match = re.search(re.escape(needle), line, re.IGNORECASE)
    return line[match.start() :] if match is not None else line


def _slice_before(line: str, needle: str, *, skip: int = 0) -> tuple[str, bool]:
    """Return ``(prefix_before_needle, found)`` searching after ``skip`` characters."""
    match = re.search(re.escape(needle), line[skip:], re.IGNORECASE)
    if match is None:
        return line, False
    return line[: skip + match.start()].rstrip(), True


def anchored(lines: list[str], predicate: dict[str, Any]) -> list[str]:
    """The lines from ``predicate.anchor`` on, up to ``anchor_end`` or a bounded size.

    Raises ``SensorError`` when the anchor is not on the page, so the watch says so.
    """
    anchor = predicate.get("anchor")
    if not isinstance(anchor, str) or not anchor.strip():
        return lines
    needle = anchor.strip()
    needle_fold = needle.casefold()
    start = next((i for i, line in enumerate(lines) if needle_fold in line.casefold()), None)
    if start is None:
        raise SensorError("The text the watch starts from is not on the page now.")
    first = _slice_from(lines[start], needle)
    end = predicate.get("anchor_end")
    end_clean = end.strip() if isinstance(end, str) and end.strip() else ""
    if end_clean:
        clipped, stopped = _slice_before(first, end_clean, skip=len(needle))
        if stopped:
            return [clipped] if clipped else []
    lines = [first, *lines[start + 1 :]]
    region: list[str] = []
    size = 0
    for i, line in enumerate(lines):
        if end_clean and i and end_clean.casefold() in line.casefold():
            prefix, _ = _slice_before(line, end_clean)
            if prefix:
                region.append(prefix)
            break
        region.append(line)
        size += len(line)
        if size >= MAX_ANCHORED_CHARS:
            break
    return region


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

    def validate_syntax(self, target: dict[str, Any], predicate: dict[str, Any]) -> str:
        """Validate URL syntax, scheme, credentials, and predicate without DNS resolution."""
        url = self.url(target)
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise TargetRefused("A page watch needs an https:// address.")
        for name in ("contains", "anchor", "anchor_end"):
            value = predicate.get(name)
            if value is not None and (not isinstance(value, str) or len(value) > 200):
                raise TargetRefused(f"The {name} text must be at most 200 characters.")
        return url

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        url = self.url(target)
        self._url_rule(url)
        for name in ("contains", "anchor", "anchor_end"):
            value = predicate.get(name)
            if value is not None and (not isinstance(value, str) or len(value) > 200):
                raise TargetRefused(f"The {name} text must be at most 200 characters.")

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
        body = got.body[:MAX_PAGE_BYTES]
        content_type = got.headers.get("content-type", "")
        text = page_text(body, content_type)
        if looks_like_shell(body, content_type, text):
            raise SensorError(
                "This page builds its content with JavaScript, so a plain page check sees only "
                "an empty shell and cannot tell what changed. Watch a page that shows its text "
                "without scripts, such as a feed or a plain version."
            )
        lines = anchored(page_lines(body, content_type), predicate)
        if predicate.get("ignore_noise") is True:
            lines = [n for n in (strip_noise(line) for line in lines) if n]
        watched = "\n".join(lines)
        found = contains(predicate, watched)
        if lines:
            digest = fingerprint("page-lines", [line_hash(line) for line in lines])
        else:
            digest = fingerprint("page-bytes", hashlib.sha256(got.body).hexdigest())
        added, seen = diff_lines(lines, old.get("lines"))
        occurrence = int(old.get("occurrence") or 0)
        rearmed = bool(predicate.get("contains")) and found and old.get("found") is False
        if rearmed:
            occurrence += 1
        new = {
            "etag": got.headers.get("etag"),
            "last_modified": got.headers.get("last-modified"),
            "fingerprint": digest,
            "found": found,
            "lines": seen,
            "occurrence": occurrence,
        }
        if "fingerprint" not in old or "lines" not in old:
            return Reading(changed=False, cursor=new)  # the baseline (or the first line record)
        if digest == old.get("fingerprint") or not found:
            return Reading(changed=False, cursor=new)
        hits = [line for line in added if contains(predicate, line)]
        if not hits and predicate.get("contains") and old.get("found") is not True:
            # The text came back on a line seen before: still news, once.
            hits = [line for line in lines if contains(predicate, line)][:MAX_SHOWN]
        if not hits and not lines:
            hits = ["(the page changed but has no readable text)"]
        if not hits:
            return Reading(changed=False, cursor=new)  # only removed or reordered lines
        host = urllib.parse.urlsplit(url).hostname or url
        joined = "\n".join(hits)
        fp_parts: list[Any] = [url, [line_hash(line) for line in hits]]
        if occurrence:
            fp_parts.append(occurrence)
        return Reading(
            changed=True,
            cursor=new,
            fingerprint=fingerprint("page-added", *fp_parts),
            title=f"{host} changed",
            summary=excerpt(joined, predicate, 280),
            source_label=f"Page {host}",
            evidence={
                "url": redact(url),
                "excerpt": excerpt(joined, predicate),
                "added": [line[:200] for line in hits[:MAX_SHOWN]],
                "added_count": len(hits),
                "truncated": truncated,
            },
        )
