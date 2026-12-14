"""SPA's own events as watches (ADR-0060): an update ready, a skill draft waiting, a download
finished, a task that ended unsure, stopped, failed or waits for the user. The composition root
posts them; a watch sees only those after its baseline.

Every event gets a sortable key ``"<UTC milliseconds, 16 digits>-<sequence, 6 digits>"``. Keys
only grow, within a process even when the clock steps back, and across a restart because the
clock has moved on, so a watch's stored cursor stays meaningful after SPA restarts. A cursor
from before these keys (a plain number) counts as older than every key.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from spa_core.services.sensors.base import Reading, TargetRefused, fingerprint

SPA_EVENTS = (
    "update_ready",
    "skill_draft",
    "download_finished",
    "task_unsure",
    "task_stopped",
    "task_failed",
    "task_waiting",
)
KEPT = 100
MAX_SEQ = 999_999
MAX_META_KEYS = 20
MAX_LISTED = 10
_KEY = re.compile(r"^\d{16}-\d{6}$")
_RESERVED = frozenset({"event", "key", "count", "title", "detail", "events", "id"})


def event_key(ms: int, seq: int) -> str:
    return f"{ms:016d}-{seq:06d}"


def _parse(key: str) -> tuple[int, int]:
    ms, seq = key.split("-")
    return int(ms), int(seq)


def cursor_key(cursor: Any) -> str | None:
    """A stored cursor as a key: None for no baseline yet, ``""`` for a legacy number.

    ``""`` sorts before every key, so a watch made before restart-safe keys sees every event
    posted since, instead of none or a crash.
    """
    if cursor is None:
        return None
    if isinstance(cursor, str) and _KEY.match(cursor):
        return cursor
    if isinstance(cursor, dict):
        return cursor_key(cursor.get("last_seq", cursor.get("key")))
    return ""  # an old integer counter, a numeric string or anything unreadable


def _meta(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Plain, bounded metadata: short string keys with scalar values only."""
    if not isinstance(meta, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in meta.items():
        if len(out) >= MAX_META_KEYS:
            break
        if not isinstance(key, str) or not key or len(key) > 40 or key in _RESERVED:
            continue
        if isinstance(value, str):
            out[key] = value[:200]
        elif value is None or isinstance(value, bool | int | float):
            out[key] = value
    return out


@dataclass(frozen=True)
class SpaEvent:
    seq: str
    kind: str
    key: str
    title: str
    detail: str
    meta: dict[str, Any] = field(default_factory=dict)


class SpaEvents:
    """A small in-memory log of SPA's own events, newest last."""

    def __init__(self, clock_ms: Callable[[], int] | None = None) -> None:
        self._lock = threading.Lock()
        self._clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._events: deque[SpaEvent] = deque(maxlen=KEPT)
        self._last = ""
        self._floor = (0, -1)  # (ms, seq) of the newest key handed out or seen

    def _next_key(self) -> str:
        ms, seq = self._floor
        now = int(self._clock_ms())
        if now > ms:
            ms, seq = now, 0
        elif seq < MAX_SEQ:
            seq += 1  # the same millisecond, or the clock stepped back: keep growing
        else:
            ms, seq = ms + 1, 0
        self._floor = (ms, seq)
        return event_key(ms, seq)

    def post(
        self,
        kind: str,
        key: str,
        title: str,
        detail: str = "",
        meta: dict[str, Any] | None = None,
    ) -> None:
        if kind not in SPA_EVENTS:
            raise ValueError(f"unknown SPA event {kind!r}")
        with self._lock:
            self._last = self._next_key()
            self._events.append(
                SpaEvent(self._last, kind, str(key)[:200], title[:120], detail[:400], _meta(meta))
            )

    def advance_past(self, key: str) -> None:
        """Make every later key greater than ``key`` (a cursor from before a clock step)."""
        if not _KEY.match(key):
            return
        with self._lock:
            self._floor = max(self._floor, _parse(key))

    @property
    def last(self) -> str:
        with self._lock:
            return self._last

    def since(self, kind: str, seq: str) -> tuple[list[SpaEvent], str]:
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
        seen = cursor_key(cursor)
        if seen:
            self._events.advance_past(seen)  # a clock that stepped back cannot hide events
        events, last = self._events.since(kind, seen or "")
        if seen is None:
            return Reading(changed=False, cursor=last)  # the baseline
        if not events:
            return Reading(changed=False, cursor=max(seen, last))
        latest = events[-1]
        evidence: dict[str, Any] = {
            **latest.meta,
            "event": kind,
            "key": latest.key,
            "id": latest.seq,
            "count": len(events),
        }
        if len(events) > 1:
            evidence["events"] = [
                {"key": e.key, "title": e.title, **e.meta} for e in events[-MAX_LISTED:]
            ]
        return Reading(
            changed=True,
            cursor=max(seen, last),
            fingerprint=fingerprint("spa", kind, latest.key),
            title=latest.title,
            summary=latest.detail,
            source_label="SPA",
            evidence=evidence,
        )
