"""Pure URL host, loopback, and registrable-domain helpers."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import unquote, urlparse, urlsplit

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


def exact_address(url: str) -> str:
    """Scheme, host and port of a website ("https://example.org:443"), which all three have to be
    the same for a permission to hold (ADR-0077); "" for anything that is not a website."""
    try:
        parts = urlsplit(url)
        port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    except ValueError:
        return ""
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host:
        return ""
    return f"{parts.scheme}://{f'[{host}]' if ':' in host else host}:{port}"


def is_loopback_url(url: str) -> bool:
    """Whether the URL points at this computer (localhost, 127.0.0.0/8, ::1)."""
    host = url_host(url)
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# Parameters that carry a sign-in secret (ADR-0050). Their values are hidden wherever an address
# is shown: to the model, in events, the chat and the audit log. The browser keeps the real one.
SECRET_PARAMS = frozenset({
    "code", "state", "token", "access_token", "id_token", "refresh_token", "session",
    "sessionid", "sid", "sig", "signature", "key", "api_key", "apikey", "auth", "password",
    "pass", "pwd", "otp", "ticket", "secret", "client_secret", "nonce", "code_verifier",
    "code_challenge", "client_assertion",
})  # fmt: skip
HIDDEN = "•••"
# Signed links name their secrets with these endings (X-Amz-Signature, X-Goog-Credential, …).
_SECRET_ENDINGS = ("token", "signature", "secret", "credential", "password", "apikey", "api_key")


def secret_param(name: str) -> bool:
    """Whether a query or fragment parameter of this name carries a secret."""
    key = name.strip().lower()
    return key in SECRET_PARAMS or key.endswith(_SECRET_ENDINGS)


_PARAM = re.compile(r"(?P<sep>^|[?&#;])(?P<key>[^=&#;?]+)=(?P<value>[^&#;]*)")
_AUTHORITY_SPLIT = re.compile(r"[/?#]")
# Full URLs with scheme, or scheme-less host.tld/path?… / #… tokens (e.g. browser address bars).
_URL_IN_TEXT = re.compile(
    r"(?P<full>[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'<>\]\)]+)"
    r"|(?P<bare>(?<![@\w.-])(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|"
    r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,})"
    r"(?::\d{1,5})?(?:/[^\s\"'<>\]\)]*)?(?P<tail>[?#][^\s\"'<>\]\)]+))"
)


def _hide_param(m: re.Match[str]) -> str:
    key = m.group("key")
    if not secret_param(unquote(key)) or not m.group("value"):
        return m.group(0)
    return f"{m.group('sep')}{key}={HIDDEN}"


def redact(url: str) -> str:
    """``url`` with sign-in secrets in its query, fragment or user info replaced by •••."""
    if "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    split = _AUTHORITY_SPLIT.search(rest)
    if split is None:
        authority, tail = rest, ""
    else:
        authority, tail = rest[: split.start()], rest[split.start() :]
    if "@" in authority:
        authority = f"{HIDDEN}@{authority.rsplit('@', 1)[1]}"
    return f"{scheme}://{authority}{_PARAM.sub(_hide_param, tail)}"


def redact_text(text: str) -> str:
    """``text`` with sign-in secrets hidden in any URL-like token, with or without ``://``
    (ADR-0050 §3). Leaves plain prose and host names untouched."""
    if not text or ("?" not in text and "#" not in text and "://" not in text):
        return text

    def replace(m: re.Match[str]) -> str:
        full = m.group("full")
        if full is not None:
            return redact(full)
        bare = m.group("bare")
        tail = m.group("tail")
        prefix = bare[: len(bare) - len(tail)]
        return prefix + _PARAM.sub(_hide_param, tail)

    return _URL_IN_TEXT.sub(replace, text)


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
