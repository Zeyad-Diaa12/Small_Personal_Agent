"""The anti-nagging contract (ADR-0060 §5), decided by code alone.

For one real change of one watch, ``NoticeGate.decide`` says whether it is dropped, goes to the
inbox quietly, or may interrupt (a small notice by the character). In order:

1. a change already reported (same fingerprint) is dropped;
2. a watch that changed on K checks in a row is flapping: this item still reaches the inbox and
   the watch is paused (``paused_reason="noisy"``) until the user resumes it;
3. everything else reaches the inbox, and interrupts only when none of these hold: the watch
   interrupted within its cooldown (1 h), the day's interrupt budget (3) is spent, quiet hours,
   the user is busy, in full screen or presenting, SPA runs a task, or the user dismissed this
   watch's last 3 items (demoted to inbox only until they open one).

"Inbox only" is silent for every watch, reminders included (ADR-0065). Other reminders skip the
cooldown and the budget, and an urgent one also skips quiet hours. The budget is counted when a
notice is shown, once per item, and a ledger keeps it across restarts.

The gate never changes a watch the user made; the service stores what it decides.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, Protocol

COOLDOWN_S = 3600
DAILY_INTERRUPTS = 3
DEMOTE_AFTER = 3
NOISY_AFTER = 6

Action = Literal["drop", "inbox", "interrupt"]


class InterruptLedger(Protocol):
    """Where the day's shown interrupts are kept, so a restart does not refill the budget."""

    def interrupts_on(self, day: str) -> int: ...
    def charge_interrupt(self, item_id: str, day: str) -> bool: ...


@dataclass(frozen=True)
class Verdict:
    action: Action
    reasons: tuple[str, ...] = ()
    pause_reason: str | None = None


def in_quiet_hours(now: datetime, start: str, end: str) -> bool:
    """Whether the local time of ``now`` is in [start, end); the span may pass midnight."""
    if start == end:
        return False
    t = now.astimezone().strftime("%H:%M")
    if start < end:
        return start <= t < end
    return t >= start or t < end


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class NoticeGate:
    def __init__(
        self,
        *,
        focus_busy: Callable[[], str] = lambda: "",
        agent_busy: Callable[[], bool] = lambda: False,
        cooldown_s: float = COOLDOWN_S,
        daily_interrupts: int = DAILY_INTERRUPTS,
        demote_after: int = DEMOTE_AFTER,
        noisy_after: int = NOISY_AFTER,
        ledger: InterruptLedger | None = None,
    ) -> None:
        """``focus_busy`` returns why the user should not be interrupted ("busy", "fullscreen",
        "presentation") or "" when they may be."""
        self._focus_busy = focus_busy
        self._agent_busy = agent_busy
        self._cooldown = timedelta(seconds=cooldown_s)
        self._daily = daily_interrupts
        self._demote_after = demote_after
        self._noisy_after = noisy_after
        self._ledger = ledger
        self._lock = threading.Lock()
        self._day: date | None = None
        self._interrupts = 0

    def interrupts_today(self, now: datetime) -> int:
        today = now.astimezone().date()
        if self._ledger is not None:
            return self._ledger.interrupts_on(today.isoformat())
        with self._lock:
            return self._interrupts if self._day == today else 0

    def limits(self, state: dict[str, Any], now: datetime, *, shown: int = 0) -> list[str]:
        """Why an ordinary notice must wait: the watch's cooldown or the day's budget. ``shown``
        counts notices handed to the companion that it has not confirmed yet."""
        reasons = []
        last = _when(state.get("last_notified_at"))
        if last is not None and now - last < self._cooldown:
            reasons.append("cooldown")
        if self.interrupts_today(now) + shown >= self._daily:
            reasons.append("budget")
        return reasons

    def decide(
        self,
        state: dict[str, Any],
        fingerprint: str,
        *,
        now: datetime,
        quiet: tuple[bool, str, str] = (False, "22:00", "08:00"),
        may_flap: bool = True,
        inbox_only: bool = False,
        is_reminder: bool = False,
        urgent: bool = False,
    ) -> Verdict:
        """``may_flap`` is False for watches that match on purpose every time (a timer)."""
        if fingerprint and fingerprint == state.get("last_fingerprint"):
            return Verdict("drop", ("duplicate",))
        reasons: list[str] = []
        pause = None
        matches = int(state.get("consecutive_matches") or 0) + 1
        if may_flap and matches >= self._noisy_after:
            reasons.append("noisy")
            pause = "noisy"
        enabled, start, end = quiet
        if enabled and not (is_reminder and urgent) and in_quiet_hours(now, start, end):
            reasons.append("quiet_hours")
        if inbox_only:
            return Verdict("inbox", (*reasons, "notice"), pause)
        if not is_reminder:
            reasons += self.limits(state, now)
        focus = self._focus_busy()
        if focus:
            reasons.append(focus)
        if self._agent_busy():
            reasons.append("agent_busy")
        if not is_reminder and int(state.get("consecutive_dismissals") or 0) >= self._demote_after:
            reasons.append("demoted")
        return Verdict("inbox" if reasons else "interrupt", tuple(reasons), pause)

    def delivered(
        self, verdict: Verdict, now: datetime, *, is_reminder: bool = False, item_id: str = ""
    ) -> None:
        """Count an interrupt that was shown against today's budget."""
        if verdict.action != "interrupt" or is_reminder:
            return
        today = now.astimezone().date()
        if self._ledger is not None and item_id:
            self._ledger.charge_interrupt(item_id, today.isoformat())
            return
        with self._lock:
            if self._day != today:
                self._day, self._interrupts = today, 0
            self._interrupts += 1
