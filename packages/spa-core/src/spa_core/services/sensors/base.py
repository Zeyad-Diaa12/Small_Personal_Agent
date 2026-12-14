"""What every Tier 1 check shares (ADR-0060): a reading, refusals and fingerprints."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


class TargetRefused(ValueError):
    """A watch target SPA may not watch (a secret, SPA's own data, outside allowed folders)."""


class SensorError(RuntimeError):
    """A check could not run this time (unreachable page, missing tool); retried later."""


@dataclass(frozen=True)
class Reading:
    """One check's result. ``changed`` is True only for a real change after the baseline."""

    changed: bool
    cursor: Any = None
    fingerprint: str = ""
    title: str = ""
    summary: str = ""
    source_label: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


class Sensor(Protocol):
    kind: str

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        """Raise ``TargetRefused`` for a target this sensor may not check."""
        ...

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading: ...

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        """What a check sends off this computer, or None when it stays local."""
        ...


def fingerprint(*parts: Any) -> str:
    """A stable short digest of ``parts`` (JSON, sorted keys)."""
    data = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:32]


def contains(predicate: dict[str, Any], text: str) -> bool:
    """The ``contains`` predicate: True when it is unset or ``text`` has it (any case)."""
    needle = predicate.get("contains")
    if not isinstance(needle, str) or not needle.strip():
        return True
    return needle.strip().casefold() in text.casefold()


def excerpt(text: str, predicate: dict[str, Any], size: int = 400) -> str:
    """A short piece of ``text`` around the ``contains`` match, or its start."""
    needle = predicate.get("contains")
    start = 0
    if isinstance(needle, str) and needle.strip():
        found = text.casefold().find(needle.strip().casefold())
        start = max(0, found - size // 4) if found >= 0 else 0
    piece = text[start : start + size]
    return ("…" if start else "") + piece + ("…" if start + size < len(text) else "")


# ---- two-layer diffing ---------------------------------------------------------------------------
# A feed (mail, news, a list) grows: what matters is what is new since the last check, not
# whether the whole result changed. Layer 1 tells items apart by a stable ID field; layer 2,
# for plain text, by the hash of each normalized line. Both keep a bounded, ordered record of
# what they have seen in the watch's cursor (stored as JSON).

ID_FIELDS = ("id", "uid", "messageId", "message_id", "key", "guid")
_COLLECTION_KEYS = frozenset(
    {"items", "messages", "emails", "events", "records", "results", "entries", "issues", "data"}
)
MAX_SEEN_IDS = 200
MAX_SEEN_LINES = 400
_ITEM_DEPTH = 4
_LINE_SPACE = re.compile(r"\s+")


def item_id(item: Any) -> str | None:
    """The stable ID of a structured item (the first ID field with a plain value), or None."""
    if not isinstance(item, dict):
        return None
    for name in ID_FIELDS:
        value = item.get(name)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, str | int | float) and str(value).strip():
            return f"{name}:{str(value).strip()[:200]}"
    return None


def _is_item_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(v, dict) for v in value)
        and any(item_id(v) is not None for v in value)
    )


def find_items(data: Any) -> list[dict[str, Any]] | None:
    """The first list of ID-bearing objects in ``data`` (breadth first, a few levels deep).

    An empty root list or an empty list under a known collection key returns ``[]`` so a feed
    that starts empty establishes an item baseline rather than falling back to line mode.
    """
    if data == []:
        return []
    empty_collection = False
    level: list[Any] = [data]
    for _ in range(_ITEM_DEPTH + 1):
        found: list[Any] = []
        for value in level:
            if _is_item_list(value):
                return list(value)
            if isinstance(value, dict):
                for key, child in value.items():
                    if (
                        isinstance(child, list)
                        and not child
                        and str(key).casefold() in _COLLECTION_KEYS
                    ):
                        empty_collection = True
                    elif isinstance(child, dict | list):
                        found.append(child)
            elif isinstance(value, list):
                found.extend(v for v in value if isinstance(v, dict | list))
        if not found:
            return [] if empty_collection else None
        level = found[:200]
    return [] if empty_collection else None


def stable_key(item: dict[str, Any]) -> str:
    """An item's ID, or a digest of its content when it has none."""
    return item_id(item) or "h:" + fingerprint("item", item)[:20]


def _roll(seen: Iterable[str], current: list[str], limit: int) -> list[str]:
    """``seen`` with ``current`` moved to the newest end, cut to the last ``limit``."""
    present = set(current)
    kept = [s for s in seen if s not in present]
    return [*kept, *current][-limit:]


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str)]


def diff_items(
    items: list[dict[str, Any]], seen: Any, limit: int = MAX_SEEN_IDS
) -> tuple[list[dict[str, Any]], list[str]]:
    """Layer 1: the items whose ID is not in ``seen``, and the new ``seen`` record.

    Only the first ``limit`` items count, so every item counted stays remembered.
    """
    old = _strings(seen)
    known = set(old)
    current: list[str] = []
    new: list[dict[str, Any]] = []
    for item in items[:limit]:
        key = stable_key(item)
        if key in current:
            continue
        current.append(key)
        if key not in known:
            new.append(item)
    return new, _roll(old, current, limit)


def normalize_line(line: str) -> str:
    return _LINE_SPACE.sub(" ", line).strip()


def line_hash(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()[:16]


def text_lines(text: str | Iterable[str]) -> list[str]:
    """The normalized, non-empty lines of ``text`` (or of the given lines)."""
    raw = text.splitlines() if isinstance(text, str) else text
    return [n for n in (normalize_line(line) for line in raw) if n]


def diff_lines(
    text: str | Iterable[str], seen: Any, limit: int = MAX_SEEN_LINES
) -> tuple[list[str], list[str]]:
    """Layer 2: the normalized lines whose hash is not in ``seen``, and the new record.

    Only the first ``limit`` distinct lines count, so every line counted stays remembered.
    """
    old = _strings(seen)
    known = set(old)
    current: list[str] = []
    new: list[str] = []
    for line in text_lines(text):
        digest = line_hash(line)
        if digest in current:
            continue
        if len(current) >= limit:
            break
        current.append(digest)
        if digest not in known:
            new.append(line)
    return new, _roll(old, current, limit)


def item_text(item: Any, field_name: str | None = None) -> str:
    """The text a ``contains`` predicate looks at: one field, or the whole item's values."""
    if field_name and isinstance(item, dict):
        value = item.get(field_name)
        return value if isinstance(value, str) else "" if value is None else json.dumps(value)
    if isinstance(item, str):
        return item
    return json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)


_SUMMARY_FIELDS = ("subject", "title", "name", "from", "sender", "snippet", "summary", "text")


def item_summary(item: dict[str, Any], size: int = 200) -> dict[str, str]:
    """A short, bounded picture of an item: its ID and a few telling fields."""
    parts = [
        f"{name}: {normalize_line(str(item[name]))}"
        for name in _SUMMARY_FIELDS
        if isinstance(item.get(name), str | int | float) and str(item[name]).strip()
    ]
    text = " · ".join(parts) if parts else normalize_line(item_text(item))
    return {"id": stable_key(item), "text": text[:size]}
