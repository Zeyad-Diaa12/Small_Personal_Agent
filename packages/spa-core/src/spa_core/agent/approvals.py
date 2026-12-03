"""Actions waiting for the user's answer (ADR-0012 §4).

The agent's thread blocks in :meth:`ApprovalBroker.wait` until the user answers on the
companion's approval card. There is no timeout: without an answer, nothing runs.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from spa_core.policy import Decision


@dataclass
class PendingApproval:
    id: str
    tool: str
    arguments: dict[str, Any]
    decision: Decision
    details: dict[str, Any] = field(default_factory=dict)
    event: threading.Event = field(default_factory=threading.Event)
    answer: str = ""  # approve | reject
    scope: str = "once"

    def describe(self) -> dict[str, Any]:
        """The card's content, as sent to the companion."""
        return {
            "approval_id": self.id,
            "tool": self.tool,
            "arguments": self.arguments,
            "risk": self.decision.risk,
            "reason": self.decision.reason,
            "scopes": list(self.decision.scopes),
            **self.details,
        }


class ApprovalBroker:
    """Holds the open approval requests and hands the user's answer to the waiting task."""

    def __init__(self) -> None:
        self._pending: dict[str, PendingApproval] = {}
        self._lock = threading.Lock()

    def open(
        self, tool: str, arguments: dict[str, Any], decision: Decision, details: dict[str, Any]
    ) -> PendingApproval:
        pending = PendingApproval(uuid.uuid4().hex, tool, arguments, decision, details)
        with self._lock:
            self._pending[pending.id] = pending
        return pending

    def wait(self, pending: PendingApproval) -> None:
        """Block until the user answers (or the task is cancelled, which rejects)."""
        pending.event.wait()
        with self._lock:
            self._pending.pop(pending.id, None)

    def respond(self, approval_id: str, answer: str, scope: str = "once") -> None:
        with self._lock:
            pending = self._pending.get(approval_id)
            if pending is None or pending.event.is_set():
                raise KeyError("no such pending approval")
            if answer not in ("approve", "reject"):
                raise ValueError("answer must be approve or reject")
            if answer == "approve" and scope not in pending.decision.scopes:
                raise ValueError(f"scope {scope!r} is not offered for this action")
            pending.answer, pending.scope = answer, scope
            pending.event.set()

    def reject_all(self) -> None:
        with self._lock:
            for pending in self._pending.values():
                if not pending.event.is_set():
                    pending.answer = "reject"
                    pending.event.set()

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()

    def describe(self) -> list[dict[str, Any]]:
        with self._lock:
            return [p.describe() for p in self._pending.values() if not p.event.is_set()]
