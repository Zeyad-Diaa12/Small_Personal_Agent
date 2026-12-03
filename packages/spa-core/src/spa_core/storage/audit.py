"""The audit log (ADR-0012 §5): every tool call, decision and result, as local JSON lines."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_MAX_FIELD = 4000
_MAX_TAIL_BYTES = 4 * 1024**2
_SECRET_FIELD = re.compile(
    r"(?:password|authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|secret)", re.I
)


def _clip(value: Any, mask: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        text = mask(value)
        return text if len(text) <= _MAX_FIELD else text[:_MAX_FIELD] + "…"

    if isinstance(value, dict):
        return {
            k: "•••" if _SECRET_FIELD.fullmatch(str(k)) else _clip(v, mask)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_clip(v, mask) for v in value]
    return value


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.mask: Callable[[str], str] = lambda text: text
        self._lock = threading.Lock()

    def write(self, kind: str, **data: Any) -> dict[str, Any]:
        entry = {"time": datetime.now(UTC).isoformat(timespec="seconds"), "kind": kind}
        entry.update(_clip(data, self.mask))
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def tail(self, n: int = 100) -> list[dict[str, Any]]:
        n = min(500, n)
        if n <= 0 or not self.path.exists():
            return []
        with self._lock, self.path.open("rb") as file:
            end = file.seek(0, 2)
            start = file.seek(max(0, end - _MAX_TAIL_BYTES))
            lines = file.read(_MAX_TAIL_BYTES).decode("utf-8", errors="replace").splitlines()
        lines = lines[int(start > 0) :][-n:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
