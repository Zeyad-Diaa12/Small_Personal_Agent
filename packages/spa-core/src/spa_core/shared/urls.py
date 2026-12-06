"""Pure URL host, loopback, and registrable-domain helpers."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse, urlsplit

# Second-level labels under a country code: "bbc.co.uk" is one site, not "co.uk".
SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "edu", "ac"})


def url_host(url: str) -> str:
    """Lowercase hostname parsed from ``url``, or empty string if invalid/absent."""
    try:
        return (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return ""


def host_of(url: str) -> str:
    """The host a task grant names (ADR-0041 note): ``mail.google.com``, not ``google.com``,
    so allowing one site never covers others on the same domain where anyone can publish."""
    return (urlparse(url).hostname or "").lower().rstrip(".").removeprefix("www.")


def is_loopback_url(url: str) -> bool:
    """Whether the URL points at this computer (localhost, 127.0.0.0/8, ::1)."""
    host = url_host(url)
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def registrable_domain(url: str) -> str:
    """The site a URL belongs to: ``mail.google.com`` -> ``google.com``; "" for no host."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if not host:
        return ""
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    if labels[-2] in SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])
