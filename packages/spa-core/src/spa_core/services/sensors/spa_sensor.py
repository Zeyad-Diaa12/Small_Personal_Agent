"""SPA's own events as watches (ADR-0060): an update ready, a skill draft waiting, a download
finished. The composition root posts them; a watch sees only those after its baseline."""

from __future__ import annotations

import itertools
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from spa_core.services.sensors.base import Reading, TargetRefused, fingerprint

SPA_EVENTS = ("update_ready", "skill_draft", "download_finished")
KEPT = 100


@dataclass(frozen=True)
class SpaEvent:
    seq: int
    kind: str
    key: str
    title: str
    detail: str


class SpaEvents:
    """A small in-memory log of SPA's own events, newest last."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = itertools.count(1)
        self._events: deque[SpaEvent] = deque(maxlen=KEPT)
        self._last = 0

    def post(self, kind: str, key: str, title: str, detail: str = "") -> None:
        if kind not in SPA_EVENTS:
            raise ValueError(f"unknown SPA event {kind!r}")
        with self._lock:
            self._last = next(self._seq)
            self._events.append(SpaEvent(self._last, kind, key, title[:120], detail[:400]))

    def since(self, kind: str, seq: int) -> tuple[list[SpaEvent], int]:
        with self._lock:
            return [e for e in self._events if e.kind == kind and e.seq > seq], self._last


class SpaSensor:
    kind = "spa"

    def __init__(self, events: SpaEvents) -> None:
        self._events = events

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        if target.get("event") not in SPA_EVENTS:
            raise TargetRefused("An SPA watch needs one of: " + ", ".join(SPA_EVENTS) + ".")

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        kind = str(target.get("event"))
        seen = cursor if isinstance(cursor, int) else None
        events, last = self._events.since(kind, seen or 0)
        if seen is None:
            return Reading(changed=False, cursor=last)  # the baseline
        if not events:
            return Reading(changed=False, cursor=max(seen, last))
        latest = events[-1]
        return Reading(
            changed=True,
            cursor=last,
            fingerprint=fingerprint("spa", kind, latest.key),
            title=latest.title,
            summary=latest.detail,
            source_label="SPA",
            evidence={"event": kind, "key": latest.key, "count": len(events)},
        )
