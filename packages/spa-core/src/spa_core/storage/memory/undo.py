"""In-memory undo stack and listener dispatch for chat-made memory changes."""

from __future__ import annotations

import contextlib
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from spa_core.storage.memory.schema import UNDO_KEPT


class UndoStack:
    """Tracks recent reversible memory mutations and notifies a listener."""

    def __init__(self, lock: threading.Lock) -> None:
        self._lock = lock
        self._undo: OrderedDict[str, Callable[[], Any]] = OrderedDict()
        self.listener: Callable[[dict[str, Any]], None] = lambda change: None

    def record(self, action: str, *, undo: Callable[[], Any], **change: Any) -> None:
        change_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._undo[change_id] = undo
            while len(self._undo) > UNDO_KEPT:
                self._undo.popitem(last=False)
        if "note_id" in change:
            change["id"] = change.pop("note_id")
        self.notify({"action": action, "change_id": change_id, **change})

    def undo(self, change_id: str) -> bool:
        with self._lock:
            revert = self._undo.pop(change_id, None)
        if revert is None:
            return False
        revert()
        self.notify({"action": "undone", "change_id": change_id})
        return True

    def clear(self) -> None:
        self._undo.clear()

    def notify(self, change: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            self.listener(change)
