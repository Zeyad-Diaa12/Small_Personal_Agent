"""UTC timestamp helper shared across storage modules."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> str:
    """Current UTC timestamp in ISO-8601 seconds format."""
    return datetime.now(UTC).isoformat(timespec="seconds")
