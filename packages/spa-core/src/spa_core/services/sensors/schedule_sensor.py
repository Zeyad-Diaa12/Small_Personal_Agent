"""Time watches (ADR-0060, ADR-0065): a local time of day, an interval, or one moment.

A schedule starts when its watch is activated. The cursor then says what is due next:

- a repeat (``every_s``) keeps the next due instant, one full interval after activation;
- a time of day (``at`` as HH:MM, with optional ``days``) keeps the local date it last covered,
  so it follows the computer's time zone;
- one moment (``at`` or ``once_at`` as a date and time) keeps ``"fired"`` once it rang;
- a delay (``in_minutes``) waits for approval: ``activate`` turns it into one moment.

Rings missed while the computer slept or SPA was closed become one late ring.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

from spa_core.services.sensors.base import Reading, TargetRefused, fingerprint

MIN_EVERY_S = 60
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_CLOCK = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_KEYS = ("at", "every_s", "once_at", "in_minutes")
# A ring this much after its time says when it was due.
_LATE = timedelta(minutes=2)
_FIRED = "fired"


def _every_words(seconds: float) -> str:
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds % size == 0:
            n = int(seconds // size)
            return f"{n} {unit}" if n == 1 else f"{n} {unit}s"
    return f"{seconds:g} seconds"


def _days_words(days: Any) -> str:
    chosen = [name for key, name in zip(DAYS, _DAY_NAMES, strict=True) if key in days]
    if chosen == list(_DAY_NAMES[:5]):
        return "weekday"
    if len(chosen) == len(DAYS):
        return "day"
    return " and ".join(filter(None, (", ".join(chosen[:-1]), chosen[-1])))


def describe_schedule(target: dict[str, Any]) -> str:
    """A time watch's schedule in plain words, for the person approving it and the model."""
    every = target.get("every_s")
    if isinstance(every, int) and not isinstance(every, bool):
        return f"Repeats every {_every_words(every)}."
    minutes = target.get("in_minutes")
    if isinstance(minutes, (int, float)) and not isinstance(minutes, bool):
        return f"Once, {_every_words(minutes * 60)} after you approve it."
    at = target.get("at")
    if isinstance(at, str) and _CLOCK.fullmatch(at) and "once_at" not in target:
        return f"Every {_days_words(target.get('days', DAYS))} at {at}."
    try:
        moment = ScheduleSensor.one_shot_at(target)
    except TargetRefused:
        return "Unclear time."
    if moment is None:
        return "Unclear time."
    return f"Once, on {moment.astimezone().strftime('%Y-%m-%d at %H:%M')}."


def schedule_of(target: dict[str, Any]) -> dict[str, Any]:
    """The part of a time target that decides when it rings; the label is only shown."""
    return {key: value for key, value in target.items() if key != "label"}


def local_instant(wall: datetime, tz: tzinfo | None = None) -> datetime:
    """The UTC instant of a local clock time. A time the clock skips gives the first instant after
    the gap, and a time it repeats gives the first of the two. ``tz`` None is this computer's."""

    def at(fold: int) -> datetime:
        return wall.replace(tzinfo=tz, fold=fold).astimezone(UTC)

    def shown(moment: datetime) -> datetime:
        return moment.astimezone(tz).replace(tzinfo=None, fold=0)

    first, second = at(0), at(1)
    if shown(first) == wall:
        return first
    step = min(first, second).replace(second=0, microsecond=0)
    while shown(step) < wall:
        step += timedelta(minutes=1)
    return step


class ScheduleSensor:
    kind = "time"

    def __init__(self, tz: Callable[[], tzinfo | None] = lambda: None) -> None:
        """``tz`` is the local time zone, read on every check; None means the computer's own."""
        self._tz = tz

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        given = [k for k in _KEYS if k in target]
        if len(given) != 1:
            raise TargetRefused("A time watch needs exactly one of: at, every_s, once_at.")
        key = given[0]
        value = target[key]
        if "urgent" in predicate and not isinstance(predicate["urgent"], bool):
            raise TargetRefused("urgent must be true or false.")
        if key == "every_s" and (
            not isinstance(value, int) or isinstance(value, bool) or value < MIN_EVERY_S
        ):
            raise TargetRefused(f"The interval must be at least {MIN_EVERY_S} seconds.")
        if key == "in_minutes" and (type(value) not in (int, float) or not value > 0):
            raise TargetRefused("in_minutes must be a positive number.")
        if key in ("at", "once_at"):
            if not isinstance(value, str):
                raise TargetRefused("A time watch needs a time or date and time as text.")
            self.one_shot_at(target, self._tz())
        if "days" in target:
            days = target["days"]
            if key != "at" or not _CLOCK.fullmatch(str(value)):
                raise TargetRefused("days goes with a time of day, such as 08:30.")
            if (
                not isinstance(days, list)
                or not days
                or any(day not in DAYS for day in days)
                or len(set(days)) != len(days)
            ):
                raise TargetRefused("days must list different days from: " + ", ".join(DAYS) + ".")

    @staticmethod
    def one_shot_at(target: dict[str, Any], tz: tzinfo | None = None) -> datetime | None:
        value = target.get("once_at", target.get("at"))
        if value is None or ("once_at" not in target and _CLOCK.fullmatch(str(value))):
            return None
        try:
            if len(str(value)) <= 10:
                raise ValueError("missing time")
            moment = datetime.fromisoformat(str(value))
            if moment.tzinfo is not None:
                return moment.astimezone(UTC)
            if "once_at" in target:
                raise ValueError("needs a timezone")
            return local_instant(moment, tz)
        except (ValueError, OverflowError, OSError) as exc:
            raise TargetRefused("Use a time like 08:30 or an ISO date and time.") from exc

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        return None

    # ---- when it rings -----------------------------------------------------------------------
    def activate(self, target: dict[str, Any], now: datetime) -> tuple[dict[str, Any], Any]:
        """Start the schedule at ``now``: the stored target and the first cursor. A delay counts
        from here, and a moment that has passed is refused, so the user can choose another."""
        minutes = target.get("in_minutes")
        if minutes is not None:
            try:
                at = now + timedelta(minutes=minutes)
            except (OverflowError, ValueError) as exc:
                raise TargetRefused("The reminder's time is out of range.") from exc
            rest = {k: v for k, v in target.items() if k != "in_minutes"}
            return {**rest, "at": at.isoformat()}, None
        moment = self.one_shot_at(target, self._tz())
        if moment is not None:
            if moment < now:
                raise TargetRefused("That time has passed. Choose a new date and time.")
            return target, None
        if "every_s" in target:
            return target, self._every_cursor(now + timedelta(seconds=int(target["every_s"])))
        return target, self._days(target, now)[0][0].isoformat()

    def upcoming(
        self, target: dict[str, Any], cursor: Any, now: datetime, count: int = 1
    ) -> list[datetime]:
        """The next due instants, soonest first. One that is already due comes first."""
        if target.get("in_minutes") is not None:
            return [now + timedelta(minutes=target["in_minutes"])]
        moment = self.one_shot_at(target, self._tz())
        if moment is not None:
            return [] if cursor == _FIRED else [moment]
        if "every_s" in target:
            every = timedelta(seconds=int(target["every_s"]))
            due = self._every_due(cursor, every, now)
            return [due + every * n for n in range(count)]
        latest, later = self._days(target, now)
        waiting = [latest[1]] if latest[0].isoformat() > self._covered(cursor, latest, now) else []
        return [*waiting, *later][:count]

    @staticmethod
    def _every_cursor(due: datetime) -> dict[str, str]:
        return {"due": due.astimezone(UTC).isoformat()}

    @staticmethod
    def _every_due(cursor: Any, every: timedelta, now: datetime) -> datetime:
        if isinstance(cursor, dict) and isinstance(cursor.get("due"), str):
            due = datetime.fromisoformat(cursor["due"])
        elif isinstance(cursor, int):  # before ADR-0065: the clock bucket that rang last
            due = datetime.fromtimestamp((cursor + 1) * every.total_seconds(), UTC)
        else:
            return now + every
        # The clock was set back: a ring can never be further away than one interval.
        return min(due, now + every)

    def _days(
        self, target: dict[str, Any], now: datetime
    ) -> tuple[tuple[date, datetime], list[datetime]]:
        """The last time of day that has come, with its local date, and the ones after it."""
        tz = self._tz()
        hour, minute = (int(x) for x in str(target["at"]).split(":"))
        days = target.get("days", DAYS)
        today = now.astimezone(tz).date()
        latest, later = (date.min, datetime.min.replace(tzinfo=UTC)), []
        for offset in range(-8, 23):
            day = today + timedelta(days=offset)
            if DAYS[day.weekday()] not in days:
                continue
            due = local_instant(datetime(day.year, day.month, day.day, hour, minute), tz)
            if due <= now:
                latest = (day, due)
            else:
                later.append(due)
                if len(later) == 3:
                    break
        return latest, later

    def _covered(self, cursor: Any, latest: tuple[date, datetime], now: datetime) -> str:
        """The last local date this schedule has dealt with."""
        if not isinstance(cursor, str):
            return latest[0].isoformat()  # never checked: a time already past waits
        if cursor:
            return cursor
        # Before ADR-0065 "" meant: started today, before today's time.
        return (now.astimezone(self._tz()).date() - timedelta(days=1)).isoformat()

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        label = str(target.get("label") or "Reminder")[:80]
        if "in_minutes" in target:
            raise TargetRefused("This reminder's delay starts once it is approved.")
        moment = self.one_shot_at(target, self._tz())
        if moment is not None:
            if cursor == _FIRED or now < moment:
                return Reading(changed=False, cursor=cursor)
            return self._fired(
                label, f"once:{moment.isoformat()}", _FIRED, moment, now, one_shot=True
            )
        if "at" in target:
            (day, due), _ = self._days(target, now)
            covered = self._covered(cursor, (day, due), now)
            if day.isoformat() <= covered:
                unchanged = cursor if isinstance(cursor, str) else covered
                return Reading(changed=False, cursor=unchanged)
            return self._fired(label, f"at:{day.isoformat()}", day.isoformat(), due, now)
        every = timedelta(seconds=int(target["every_s"]))
        due = self._every_due(cursor, every, now)
        if now < due:
            return Reading(changed=False, cursor=self._every_cursor(due))
        missed = (now - due) // every
        due += every * missed
        return self._fired(
            label, f"every:{target['every_s']}:{due.isoformat()}", self._every_cursor(due + every),
            due, now, missed=missed,
        )  # fmt: skip

    def _fired(
        self, label: str, slot: str, cursor: Any, due: datetime, now: datetime,
        *, one_shot: bool = False, missed: int = 0,
    ) -> Reading:  # fmt: skip
        tz = self._tz()
        local = due.astimezone(tz)
        if now - due < _LATE:
            summary = local.strftime("At %H:%M.")
        elif local.date() == now.astimezone(tz).date():
            summary = local.strftime("This was due at %H:%M.")
        else:
            summary = local.strftime("This was due on %Y-%m-%d at %H:%M.")
        if missed:
            summary += f" {missed} earlier {'ring was' if missed == 1 else 'rings were'} missed."
        return Reading(
            changed=True,
            cursor=cursor,
            fingerprint=fingerprint("time", slot),
            title=label,
            summary=summary,
            source_label="Timer",
            evidence={"slot": slot, **({"one_shot": True} if one_shot else {})},
        )
