"""Value parsing and comparison for browser form fields (ADR-0076).

Dates, times and numbers are accepted only when unambiguous and without guessing from page
language. Digits from other scripts (e.g. Arabic-Indic) are turned into ASCII 0-9 for number,
date, time and phone fields only; plain text fields keep exactly what was given.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}  # fmt: skip
_ISO_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_DMY_DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")
_SHORT_DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})$")
_MONTH_FIRST = re.compile(r"^([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$")
_DAY_FIRST = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]+)\.?,?[\s\-]+(\d{4})$")
_YEAR_MONTH_DAY = re.compile(r"^(\d{4})[\s\-]+([A-Za-z]+)\.?[\s\-]+(\d{1,2})(?:st|nd|rd|th)?$")
_TIME_24 = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_TIME_12 = re.compile(r"^(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*([ap])\.?\s*m\.?$", re.IGNORECASE)
_PLAIN_NUM = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_COMMA_NUM = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_PHONE_CHARS = re.compile(r"^[\d\s()+\-./]+$")
_SPACING_PUNCT = re.compile(r"[\s\-()]+")


def flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def normalize_digits(raw: str) -> str:
    """Turn non-ASCII decimal digits and Arabic decimal/thousands signs into ASCII."""
    out: list[str] = []
    for ch in raw:
        if ch == "\u066b":
            out.append(".")
        elif ch == "\u066c":
            out.append(",")
        elif ch == "\u2212":
            out.append("-")
        elif ch.isdecimal() and not ch.isascii():
            out.append(str(unicodedata.decimal(ch)))
        else:
            out.append(ch)
    return "".join(out)


def _make_date(year: int, month: int, day: int, raw: str) -> tuple[str | None, str]:
    try:
        return dt.date(year, month, day).isoformat(), ""
    except ValueError:
        return None, f"invalid date {raw!r}; use YYYY-MM-DD."


def parse_date(raw: str) -> tuple[str | None, str]:
    """Parse an unambiguous date into YYYY-MM-DD without guessing from page language."""
    s = normalize_digits(raw).strip()
    if m := _ISO_DATE.match(s):
        return _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)), raw)
    if m := _MONTH_FIRST.match(s):
        month = _MONTHS.get(m.group(1).casefold())
        if month is not None:
            return _make_date(int(m.group(3)), month, int(m.group(2)), raw)
    if m := _DAY_FIRST.match(s):
        month = _MONTHS.get(m.group(2).casefold())
        if month is not None:
            return _make_date(int(m.group(3)), month, int(m.group(1)), raw)
    if m := _YEAR_MONTH_DAY.match(s):
        month = _MONTHS.get(m.group(2).casefold())
        if month is not None:
            return _make_date(int(m.group(1)), month, int(m.group(3)), raw)
    if m := _DMY_DATE.match(s):
        a, b_num, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 and 1 <= b_num <= 12:
            return _make_date(y, b_num, a, raw)
        if b_num > 12 and 1 <= a <= 12:
            return _make_date(y, a, b_num, raw)
        if a == b_num and 1 <= a <= 12:
            return _make_date(y, a, b_num, raw)
        if 1 <= a <= 12 and 1 <= b_num <= 12:
            return (
                None,
                f"ambiguous date {raw!r}; use YYYY-MM-DD "
                f"(e.g. {y}-{a:02d}-{b_num:02d} or {y}-{b_num:02d}-{a:02d}).",
            )
        return None, f"invalid date {raw!r}; use YYYY-MM-DD."
    if _SHORT_DATE.match(s):
        return None, f"ambiguous date {raw!r}; use YYYY-MM-DD."
    return None, f"could not read date {raw!r}; use YYYY-MM-DD."


def parse_time(raw: str) -> tuple[str | None, str]:
    """Parse a time into HH:MM or HH:MM:SS."""
    s = normalize_digits(raw).strip()
    if m := _TIME_12.match(s):
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        second = int(m.group(3) or 0) if m.group(3) is not None else None
        if not (1 <= hour <= 12 and 0 <= minute <= 59 and (second is None or 0 <= second <= 59)):
            return None, f"invalid time {raw!r}; use HH:MM (24-hour)."
        ampm = m.group(4).casefold()
        if ampm == "a":
            hour = 0 if hour == 12 else hour
        elif hour != 12:
            hour += 12
        return (
            f"{hour:02d}:{minute:02d}"
            if second is None
            else f"{hour:02d}:{minute:02d}:{second:02d}",
            "",
        )
    if m := _TIME_24.match(s):
        hour = int(m.group(1))
        minute = int(m.group(2))
        second = int(m.group(3)) if m.group(3) is not None else None
        if not (0 <= hour <= 23 and 0 <= minute <= 59 and (second is None or 0 <= second <= 59)):
            return None, f"invalid time {raw!r}; use HH:MM (24-hour)."
        return (
            f"{hour:02d}:{minute:02d}"
            if second is None
            else f"{hour:02d}:{minute:02d}:{second:02d}",
            "",
        )
    return None, f"could not read time {raw!r}; use HH:MM (24-hour)."


def parse_datetime(raw: str) -> tuple[str | None, str]:
    """Parse an unambiguous datetime into YYYY-MM-DDTHH:MM(:SS)."""
    s = normalize_digits(raw).strip()
    if "T" in s:
        d_part, t_part = s.split("T", 1)
    elif m := re.match(
        r"^(.+?)\s+(\d{1,2}(?::\d{2}){0,2}(?:\s*[ap]\.?\s*m\.?)?)$", s, re.IGNORECASE
    ):
        d_part, t_part = m.group(1), m.group(2)
    else:
        return None, f"could not read date and time {raw!r}; use YYYY-MM-DDTHH:MM."
    date_val, d_err = parse_date(d_part)
    if date_val is None:
        return None, d_err
    time_val, t_err = parse_time(t_part)
    if time_val is None:
        return None, t_err
    return f"{date_val}T{time_val}", ""


def parse_number(raw: str) -> tuple[str | None, str]:
    """Parse a number, allowing unambiguous thousands commas (e.g. 1,234.50)."""
    s = normalize_digits(raw).strip()
    if _PLAIN_NUM.match(s):
        return s.lstrip("+"), ""
    if _COMMA_NUM.match(s):
        return s.replace(",", "").lstrip("+"), ""
    if "," in s:
        return None, f"ambiguous number {raw!r}; use '.' for decimals and no comma (e.g. 12.50)."
    return None, f"not a valid number {raw!r}; enter a plain number (e.g. 1234.56)."


def normalize_value(
    input_type: str, text: str, *, is_phone: bool = False
) -> tuple[str | None, str]:
    """Normalize ``text`` for the field's type; leave plain text untouched."""
    if not text.strip():
        return text, ""
    if input_type == "date":
        return parse_date(text)
    if input_type == "time":
        return parse_time(text)
    if input_type == "datetime-local":
        return parse_datetime(text)
    if input_type == "number":
        return parse_number(text)
    if is_phone:
        return normalize_digits(text), ""
    return text, ""


def _time_tuple(val: str) -> tuple[int, int, int] | None:
    m = _TIME_24.match(normalize_digits(val).strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def _phone_key(val: str) -> tuple[bool, str] | None:
    s = normalize_digits(val).strip()
    if not s or not _PHONE_CHARS.match(s):
        return None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) < 7:
        return None
    return s.startswith("+"), digits


def _same_number(a: str, b: str) -> bool:
    na, _ = parse_number(a)
    nb, _ = parse_number(b)
    if na is None or nb is None:
        return False
    try:
        return Decimal(na) == Decimal(nb)
    except InvalidOperation:
        return False


def _spacing_key(text: str) -> tuple[bool, str]:
    """Strip spaces, hyphens and brackets while keeping any leading minus sign."""
    s = text.strip()
    if s.startswith("\u2212"):
        s = "-" + s[1:]
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    return neg, _SPACING_PUNCT.sub("", s).casefold()


def values_match(input_type: str, held: str, expected: str, *, is_phone: bool = False) -> bool:
    """Compare what the page holds against what we intended to put in.

    Digit-only comparison applies only to phone fields. On other fields, spaces, hyphens and
    brackets may differ (preserving a leading minus sign), and a point or comma may differ only
    when both parse as the same number.
    """
    h = held.strip()
    e = expected.strip()
    if input_type == "date":
        return normalize_digits(h) == normalize_digits(e)
    if input_type == "time":
        ht, et = _time_tuple(h), _time_tuple(e)
        return ht is not None and ht == et
    if input_type == "datetime-local":
        nh, ne = normalize_digits(h), normalize_digits(e)
        if "T" not in nh or "T" not in ne:
            return nh == ne
        hd, ht_s = nh.split("T", 1)
        ed, et_s = ne.split("T", 1)
        return hd == ed and _time_tuple(ht_s) == _time_tuple(et_s)
    if input_type == "number":
        return _same_number(h, e)
    if is_phone:
        if flat(normalize_digits(h)) == flat(normalize_digits(e)):
            return True
        hp, ep = _phone_key(h), _phone_key(e)
        return hp is not None and ep is not None and hp[1] == ep[1] and (not ep[0] or hp[0])
    if flat(h) == flat(e):
        return True
    if _spacing_key(h) == _spacing_key(e):
        return True
    return _same_number(h, e)
