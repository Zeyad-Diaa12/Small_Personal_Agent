"""Time watches (ADR-0060): a local time of day, an interval, or one moment."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from spa_core.services.sensors.base import Reading, TargetRefused, fingerprint

MIN_EVERY_S = 60
_CLOCK = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_KEYS = ("at", "every_s", "once_at")


def _aware(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("needs a timezone")
    return moment


class ScheduleSensor:
    kind = "time"

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        given = [k for k in _KEYS if k in target]
        if len(given) != 1:
            raise TargetRefused("A time watch needs exactly one of: at, every_s, once_at.")
        key = given[0]
        value = target[key]
        if key == "at" and not (isinstance(value, str) and _CLOCK.fullmatch(value)):
            raise TargetRefused("The time of day must look like 08:30.")
        if key == "every_s" and (
            not isinstance(value, int) or isinstance(value, bool) or value < MIN_EVERY_S
        ):
            raise TargetRefused(f"The interval must be at least {MIN_EVERY_S} seconds.")
        if key == "once_at":
            try:
                _aware(str(value))
            except ValueError as exc:
                raise TargetRefused("The moment must be a date and time with a timezone.") from exc

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        label = str(target.get("label") or "Reminder")[:80]
        local = now.astimezone()
        if "at" in target:
            hour, minute = (int(x) for x in str(target["at"]).split(":"))
            due = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            today = local.date().isoformat()
            if not isinstance(cursor, str):  # the baseline: a time already past waits a day
                return Reading(changed=False, cursor=today if local >= due else "")
            if local < due or cursor == today:
                return Reading(changed=False, cursor=cursor)
            return self._fired(label, f"at:{today}", today, f"It is {target['at']}.")
        if "every_s" in target:
            every = int(target["every_s"])
            slot = int(now.timestamp()) // every
            if not isinstance(cursor, int):
                return Reading(changed=False, cursor=slot)  # the baseline
            if slot <= cursor:
                return Reading(changed=False, cursor=cursor)
            return self._fired(label, f"every:{every}:{slot}", slot, local.strftime("At %H:%M."))
        moment = _aware(str(target["once_at"])).astimezone(UTC)
        if cursor == "fired" or now < moment:
            return Reading(changed=False, cursor=cursor)
        return self._fired(
            label, f"once:{moment.isoformat()}", "fired", local.strftime("At %H:%M.")
        )

    @staticmethod
    def _fired(label: str, slot: str, cursor: Any, summary: str) -> Reading:
        return Reading(
            changed=True,
            cursor=cursor,
            fingerprint=fingerprint("time", slot),
            title=label,
            summary=summary,
            source_label="Timer",
            evidence={"slot": slot},
        )
