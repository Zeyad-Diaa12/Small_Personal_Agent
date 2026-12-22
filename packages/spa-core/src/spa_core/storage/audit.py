"""The audit log (ADR-0012 §5, ADR-0073): every tool call and decision as local JSON lines,
without the text of files, pages or commands and without keys."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.redact import first_line, scrub, scrub_value, short, short_arguments

_MAX_FIELD = 4000
_MAX_TAIL_BYTES = 4 * 1024**2


def _kept(data: dict[str, Any], mask: Callable[[str], str]) -> dict[str, Any]:
    """An entry's fields as the log keeps them (ADR-0073): every string scrubbed and clipped,
    arguments and answers shortened, and of an error only its first line."""

    def clean(text: str) -> str:
        return scrub(mask(text))

    def clip(text: str) -> str:
        text = clean(text)
        return text if len(text) <= _MAX_FIELD else text[:_MAX_FIELD] + "…"

    data = dict(data)
    if "arguments" in data:
        tool = str(data.get("tool") or "")
        data["arguments"] = short_arguments(tool, data["arguments"], clean)
    for field in ("error", "why"):
        if isinstance(data.get(field), str):
            data[field] = first_line(data[field], clean)
    if isinstance(data.get("answer"), str):
        data["answer"] = short(data["answer"])
    return scrub_value(data, clip)


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.mask: Callable[[str], str] = lambda text: text
        self._lock = threading.Lock()

    def write(self, kind: str, **data: Any) -> dict[str, Any]:
        entry = {"time": utc_now(), "kind": kind}
        entry.update(_kept(data, self.mask))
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
