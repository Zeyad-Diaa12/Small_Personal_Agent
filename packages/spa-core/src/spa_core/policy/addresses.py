"""Email addresses and phone numbers in text, to spot one that came from nowhere (ADR-0055).

Each address becomes a key (``mail:…`` or ``tel:…``) so that different ways of writing it
match: letter case for email; spacing, a country code or Arabic digits for a phone number.
"""

from __future__ import annotations

import re
import unicodedata

# The domain ends in a word, so a pinned version ("name@1.2.3") is not read as an address.
_EMAIL = re.compile(r"[\w.+%-]+@(?:[\w-]+\.)+[^\W\d_][\w-]*")
# Digits with the punctuation people group them with, optionally after a "+".
_NUMBER = re.compile(r"\+?\(?\d[\d ().\-]{6,}\d")
_DATE = re.compile(r"\d{4}[-.]\d{1,2}[-.]\d{1,2}|\d{1,2}[-.]\d{1,2}[-.]\d{4}")
SHORTEST = 8  # fewer digits than this are not read as a phone number
TAIL = 9  # the last digits that must agree, so a country code or leading zero does not matter


def _plain(text: str) -> str:
    """``text`` with every kind of digit written as 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def _digits(number: str) -> str:
    return "".join(c for c in number if c.isdigit())


def _phone(value: str) -> str | None:
    """The key for a value that is nothing but a phone number: written with a ``+``, a leading
    zero or grouped digits, so that an id, a date or an amount is not taken for one."""
    value = value.strip()
    if not _NUMBER.fullmatch(value) or _DATE.match(value):
        return None
    digits = _digits(value)
    grouped = any(c in " ()-" for c in value)
    if value.startswith("+"):
        enough = 8 <= len(digits) <= 15
    else:
        enough = 10 <= len(digits) <= 15 and (digits.startswith("0") or grouped)
    return f"tel:{digits[-TAIL:]}" if enough else None


def in_text(text: str) -> set[str]:
    """Every address mentioned anywhere in ``text``. Generous with phone numbers: this is
    what counts as seen."""
    text = _plain(text)
    found = {f"mail:{m.casefold().rstrip('.')}" for m in _EMAIL.findall(text)}
    for m in _NUMBER.findall(text):
        digits = _digits(m)
        if len(digits) >= SHORTEST:
            found.add(f"tel:{digits[-TAIL:]}")
    return found


def whole(value: str) -> str:
    """``value`` when it is nothing but one address, else ""."""
    value = value.strip()
    return value if _EMAIL.fullmatch(_plain(value)) or _phone(_plain(value)) else ""


def masked(address: str) -> str:
    """An address the user can recognise and no one else can use."""
    name, at, domain = address.partition("@")
    return f"{name[:1]}…@{domain}" if at else f"…{_digits(_plain(address))[-3:]}"


def in_call(values: list[str]) -> dict[str, str]:
    """The addresses a call's texts would send to or carry, as key → as written. Email
    addresses anywhere; a phone number only when it is a whole value."""
    found: dict[str, str] = {}
    for value in values:
        plain = _plain(value)
        for m in _EMAIL.findall(plain):
            found.setdefault(f"mail:{m.casefold().rstrip('.')}", m.rstrip("."))
        if key := _phone(plain):
            found.setdefault(key, value.strip())
    return found
