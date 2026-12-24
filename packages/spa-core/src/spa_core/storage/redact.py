"""What SPA keeps never holds a key, and long text is kept as its size only (ADR-0073).

Every rule finds spans in the text it is given; ``scrub`` masks them and ``cut`` avoids
splitting one. The patterns start only where a word starts and are bounded or possessive, so
the time grows with the length of the text and no faster."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from typing import Any

MARK = "•••"
LONG_TEXT = 200  # an argument or answer longer than this is kept as its size and hash
ERROR_CHARS = 200
COMMAND_CHARS = 500  # the user must be able to see what ran

_KEY_HEADER = r"[A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
# From BEGIN to END, or to the end of a text that was cut.
_KEY_BLOCK = re.compile(rf"-----BEGIN {_KEY_HEADER}(?:[\s\S]*?-----END {_KEY_HEADER}|[\s\S]*+)")
_KEY_END = re.compile(rf"-----END {_KEY_HEADER}")
_KEY_BODY = re.compile(r"[A-Za-z0-9+/=]++")
_KEY_LINE = 200  # a longer line is not part of a key block

_TOKENS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"gh[pousr]_[A-Za-z0-9]{20,}+"
    r"|github_pat_[A-Za-z0-9_]{30,}+"
    r"|glpat-[A-Za-z0-9_-]{20,}+"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|ya29\.[0-9A-Za-z_-]{20,}+"
    r"|GOCSPX-[A-Za-z0-9_-]{20,}+"
    r"|xox[abposr]-[A-Za-z0-9-]{10,}+"
    r"|xapp-[0-9]-[A-Za-z0-9-]{20,}+"
    r"|hf_[A-Za-z0-9]{30,}+"
    r"|npm_[A-Za-z0-9]{36}"
    r"|pypi-[A-Za-z0-9_-]{50,}+"
    r"|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}+"
    r"|whsec_[A-Za-z0-9]{24,}+"
    r"|SG\.[A-Za-z0-9_-]{16,}+\.[A-Za-z0-9_-]{16,}+"
    r"|(?:gsk|r8|xai|tvly|shpat|dop_v1)[_-][A-Za-z0-9]{30,}+"
    r"|eyJ[A-Za-z0-9_-]{4,}+\.eyJ[A-Za-z0-9_-]{2,}+\.[A-Za-z0-9_-]{4,}+"
    r")"
)
_SK = re.compile(r"(?<![A-Za-z0-9_-])sk-([A-Za-z0-9_-]{20,}+)")
_SK_RUN = re.compile(r"[A-Za-z0-9]{16}")  # a made key has one; a file name in words has none

_URL_PASSWORD = re.compile(r"(?<=://)[^\s/@:'\"\\]{0,256}+:([^\s/@'\"\\]{1,256}+)(?=@)")
_AUTHORIZATION = re.compile(
    r"(?i)(?<![A-Za-z0-9])authorization[\"']?+[ \t]{0,8}+(?:=>|[:=])[ \t]{0,8}+[\"']?+"
    r"(?P<scheme>(?:bearer|basic|token|apikey|bot)[ \t]{1,8}+)?"
    r"(?P<value>[^\s\"',;]{1,4096}+)"
)
_BEARER = re.compile(r"(?<![A-Za-z0-9_-])(?i:bearer)[ \t]{1,8}+([A-Za-z0-9._~+/=-]{16,}+)")

_KEYWORDS = r"pass|pwd|secret|token|key|credential"  # "pass" covers password and passphrase
# A name that may hold a secret: one word with a keyword in it, or "api key" and the like.
_NAME = re.compile(
    r"(?i)(?<![A-Za-z0-9_.-])(?:"
    rf"(?=[A-Za-z0-9_.-]{{0,60}}?(?:{_KEYWORDS}))[A-Za-z0-9_.-]{{1,200}}+"
    r"|(?:api|private|secret|access) key(?![A-Za-z0-9_]))"
)
# Markdown emphasis or code marks may stand on either side of the separator.
_ASSIGNED = re.compile(
    r"[\"']?+[*`]{0,3}+[ \t]{0,8}+(?P<sep>:=|=>|[:=](?!=))[*`]{0,3}+[ \t]{0,8}+"
    r"(?P<value>\"(?:[^\"\\\n]|\\.){0,4096}+\"|'(?:[^'\\\n]|\\.){0,4096}+'"
    r"|[^\s\"',;&<>)}\]]{1,256}+)"  # the head of a bare value is enough to judge it
)
_REST = re.compile(r"[^\s\"',;&<>)}\]]*+")
# The only word left on its line, with an optional comment: a setting in a file, not prose.
_LINE_VALUE = re.compile(r"([^\s]{1,4096}+)(?:[ \t]++#[^\n]{0,400}+)?+[ \t]*+\r?+(?=\n|\Z)")
_BEFORE_ENV = re.compile(r"(?:export |set |\$env:|- )?+")
_BEFORE_YAML = re.compile(r"[ \t]{0,40}+(?:- )?+")
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")

_NOT_A_VALUE = frozenset({
    "none", "null", "nil", "true", "false", "undefined", "required", "optional", "yes", "no",
    "hidden", "unknown", "missing", "invalid", "incorrect", "expired", "empty", "set", "unset",
    "str", "string", "int", "bool", "bytes", "number", "boolean", "any", "object",
})  # fmt: skip
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|~[\\/]|\.{1,2}[\\/]|/[A-Za-z0-9_.-]*+(?:/|\Z))")
_CALL = re.compile(r"[A-Za-z_][\w.]*+[(\[]")  # code: get_token(), request.form[
_DOTTED = re.compile(r"[A-Za-z_]\w*+(?:\.[A-Za-z_]\w*+)++\Z")
_WORDS_ONLY = re.compile(r"[A-Za-z_]++\Z")
_OWN_HASH = re.compile(r"v[0-9]++:[0-9a-f]++\Z")
_REFERENCE = re.compile(r"(?:\$\{?+[A-Za-z_]\w*+\}?+|%[A-Za-z_]\w*+%)\Z")
_LABEL = re.compile(r"(?i)\b(?:pass ?word|passwort|api key|token)\b")


def secret_name(name: str) -> str:
    """What kind of secret a field or variable of this name holds: "password", "pass" (also a
    word of its own), "token", else ""."""
    parts = [p.lower() for p in _PARTS.findall(name)]
    while parts and parts[-1].isdigit():
        parts.pop()
    if not parts:
        return ""
    endings = ("password", "passwd", "passwort", "passcode", "pwd", "passphrase", "secret")
    if parts[-1].endswith(endings):
        return "password"
    if parts[-1] == "pass":
        return "pass"
    tails = (parts[-1], "".join(parts[-2:]))
    keys = ("apikey", "secretkey", "accesskey", "privatekey", "accountkey")
    if parts[-1].endswith(("token", "credential", "credentials", "authorization")) or any(
        t.endswith(keys) for t in tails
    ):
        return "token"
    return "token" if "".join(parts[-3:]) == "secretkeybase" else ""


def _placeholder(value: str) -> bool:
    bare = value.strip("\"'`*_.!?:,;")
    return (
        not bare
        or bare.lower() in _NOT_A_VALUE
        or bare.startswith((MARK, "***", "...", "<", "[", "{", "${", "$("))
        or bool(_REFERENCE.match(bare) or _OWN_HASH.match(bare))
    )


def _looks_secret(value: str) -> bool:
    """For a value in the middle of a sentence or a line of code: more than a word."""
    if len(value) < 6:
        return False
    mixed = any(c.isdigit() for c in value) and any(c.isalpha() for c in value)
    return (
        mixed
        or any(c in "!@#$%^&*+~|" for c in value)
        or (len(value) >= 20 and not _DOTTED.match(value))
    )


def _unquoted_secret(value: str) -> bool:
    """A value that is neither a placeholder, a path, an address nor a piece of code."""
    if _placeholder(value) or "://" in value or _PATH.match(value) or _CALL.match(value):
        return False
    if _DOTTED.match(value):
        return False
    # A word that names a variable: ``password=user_password``, ``self.token = token``.
    return not (_WORDS_ONLY.match(value) and ("_" in value or secret_name(value)))


def _key_spans(text: str) -> Iterator[tuple[int, int]]:
    taken = 0
    for found in _KEY_BLOCK.finditer(text):
        taken = found.end()
        yield found.span()
    # An END without its BEGIN: the text starts inside a key, so the lines above are the key.
    for found in _KEY_END.finditer(text):
        start = found.start()
        if start < taken:
            continue
        while start:
            newline = text.rfind("\n", max(0, start - _KEY_LINE), start - 1)
            if newline < 0 and start > _KEY_LINE:
                break
            if not _KEY_BODY.fullmatch(text[newline + 1 : start].strip()):
                break
            start = newline + 1
        yield start, found.end()


def _assignment_spans(text: str) -> Iterator[tuple[int, int]]:
    """Values given to a secret name in .env, JSON, YAML, INI, a query or a connection string."""
    taken = 0
    for found in _NAME.finditer(text):
        if found.start() < taken:
            continue
        kind = secret_name(found.group())
        if not kind:
            continue
        assigned = _ASSIGNED.match(text, found.end())
        if assigned is None:
            continue
        start, end = assigned.span("value")
        value = assigned["value"]
        if value[0] in "\"'" and len(value) > 1:
            start, end, value = start + 1, end - 1, value[1:-1]
            # The word itself, or a sentence about it: a label on a form, not a secret.
            label = value.lower() in (found.group().lower(), "password", "token", "secret") or (
                " " in value and value[0].isupper() and _LABEL.search(value) is not None
            )
            secret = not (label or _placeholder(value) or "://" in value or _PATH.match(value))
        else:
            line = text.rfind("\n", max(0, found.start() - 100), found.start())
            prefix_known = line >= 0 or found.start() <= 100
            before = text[line + 1 : found.start()] if prefix_known else None
            in_query = found.start() > 0 and text[found.start() - 1] in "?&;"
            colon = assigned["sep"] == ":"
            pattern = _BEFORE_YAML if colon else _BEFORE_ENV
            whole = (
                _LINE_VALUE.match(text, start)
                if before is not None and pattern.fullmatch(before)
                else None
            )
            if whole is not None:  # the whole line is this setting: take all of the value
                value = whole.group(1).rstrip(",;")
                end = start + len(value)
                secret = _unquoted_secret(value)
            else:
                secret = _unquoted_secret(value) and (
                    (in_query and not colon) or _looks_secret(value)
                )
                if secret:
                    end = rest.end() if (rest := _REST.match(text, end)) else end
            if text[end : end + 1] == "<":  # a type such as Option<String>
                secret = False
        # A number after a token or a short one after "pass" is a count, not a key.
        if value.isdigit() and (kind == "token" or (kind == "pass" and len(value) < 6)):
            secret = False
        if secret:
            taken = end
            yield start, end


def _spans(text: str) -> list[tuple[int, int]]:
    """Every secret in ``text``, in order, without overlaps."""
    found: list[tuple[int, int]] = []
    if "PRIVATE KEY" in text:
        found += _key_spans(text)
    found += (m.span() for m in _TOKENS.finditer(text))
    found += (m.span() for m in _SK.finditer(text) if _SK_RUN.search(m[1]))
    found += (m.span(1) for m in _URL_PASSWORD.finditer(text))
    for m in _AUTHORIZATION.finditer(text):
        value = m["value"]
        if not _placeholder(value) and (len(value) >= 8 if m["scheme"] else _looks_secret(value)):
            found.append(m.span("value"))
    found += (
        m.span(1)
        for m in _BEARER.finditer(text)
        if any(c.isdigit() for c in m[1]) and _looks_secret(m[1])
    )
    found += _assignment_spans(text)
    merged: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def scrub(text: str) -> str:
    """``text`` with every key shape in it replaced by a short mark."""
    spans = _spans(text)
    if not spans:
        return text
    out: list[str] = []
    at = 0
    for start, end in spans:
        out += (text[at:start], MARK)
        at = end
    return "".join(out) + text[at:]


def cut(text: str, limit: int) -> int:
    """Where to cut ``text`` to at most ``limit`` characters without splitting a secret."""
    if len(text) <= limit:
        return len(text)
    return next((start for start, end in _spans(text) if start < limit < end), limit)


def _keeps(kind: str, value: Any) -> bool:
    """Whether a value under a secret name is one that says nothing: empty, a flag, a count."""
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, str):
        return _placeholder(value)
    return kind != "password" and isinstance(value, int | float)


def scrub_value(value: Any, clean: Callable[[str], str] = scrub) -> Any:
    """``value`` with every string cleaned, and whatever a secret name holds masked. Returns a
    copy: the caller's own object is not changed."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            kind = secret_name(str(key))
            kept = clean(key) if isinstance(key, str) else key
            out[kept] = MARK if kind and not _keeps(kind, item) else scrub_value(item, clean)
        return out
    if isinstance(value, list | tuple):
        return [scrub_value(v, clean) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return clean(str(value))  # a path or another object JSON cannot write as it is


def size_and_hash(text: str) -> dict[str, Any]:
    """What is kept in place of a text: its length and a short hash to tell two apart."""
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
    return {"chars": len(text), "hash": digest[:12]}


def first_line(text: str, clean: Callable[[str], str] = scrub) -> str:
    """The first line of an error, cleaned and bounded."""
    lines = clean(text).splitlines()
    return lines[0][:ERROR_CHARS] if lines else ""


def short(value: Any) -> Any:
    """``value`` with every long or multi-line string replaced by its size and hash."""
    if isinstance(value, str):
        long = len(value) > LONG_TEXT or "\n" in value or "\r" in value
        return size_and_hash(value) if long else value
    if isinstance(value, dict):
        return {k: short(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [short(v) for v in value]
    return value


def short_arguments(tool: str, arguments: Any, clean: Callable[[str], str] = scrub) -> Any:
    """A call's arguments as the log keeps them (ADR-0073): short values stay, long ones become
    their size and hash. A command stays readable."""
    if not isinstance(arguments, dict):
        return short(arguments)
    out: dict[Any, Any] = {}
    for key, value in arguments.items():
        if tool == "run_command" and key == "command" and isinstance(value, str):
            command = clean(value)
            over = len(command) > COMMAND_CHARS
            out[key] = command[:COMMAND_CHARS] + "…" if over else command
        else:
            out[key] = short(value)
    return out
