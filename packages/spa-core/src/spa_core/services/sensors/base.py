"""What every Tier 1 check shares (ADR-0060): a reading, refusals and fingerprints."""

from __future__ import annotations

import hashlib
import json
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
