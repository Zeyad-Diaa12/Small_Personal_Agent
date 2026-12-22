"""The audit log (ADR-0012 §5, ADR-0073): every tool call and decision as local JSON lines,
without the text of files, pages or commands and without keys. It is kept in four files of 5 MB
at most, for as long as the user chooses, and writing it never fails the task it records."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.redact import first_line, scrub, scrub_value, short, short_arguments

MAX_BYTES = 5 * 1024**2  # of one file
_FILES = 4  # audit.jsonl and audit.1.jsonl to audit.3.jsonl
_MAX_FIELD = 4000
_MAX_TAIL_BYTES = 4 * 1024**2
_TIME = re.compile(rb'\{"time": "([^"]+)"')  # every entry starts with when it was written

log = logging.getLogger("spa.audit")


def log_files(path: Path) -> list[Path]:
    """The live log and the older files it moves to, newest first."""
    older = (path.with_name(f"{path.stem}.{n}{path.suffix}") for n in range(1, _FILES))
    return [path, *older]


def rewrite_file(path: Path) -> Path:
    """Where a log file is rewritten before it takes the file's place."""
    return path.with_name(path.name + ".tmp")


def _fresh(line: bytes, cutoff: bytes) -> bool:
    found = _TIME.match(line)
    return found is not None and found[1] >= cutoff


def _drop_older(path: Path, cutoff: bytes) -> None:
    """Take the entries from before ``cutoff`` out of one file; a file left empty goes."""
    with path.open("rb") as source:
        if _fresh(source.readline(), cutoff):
            return  # entries are in the order they were written: nothing here is that old
        source.seek(0)
        temp = rewrite_file(path)
        kept = 0
        try:
            with temp.open("wb") as out:
                for line in source:
                    if _fresh(line, cutoff):
                        kept += out.write(line)
        except OSError:
            temp.unlink(missing_ok=True)
            raise
    try:
        if kept:
            temp.replace(path)
        else:
            path.unlink()
    finally:
        temp.unlink(missing_ok=True)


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
        try:
            entry.update(_kept(data, self.mask))
            text = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
            line = text.encode("utf-8", errors="replace")
            with self._lock:
                self._rotate(len(line))
                with self.path.open("ab") as file:
                    file.write(line)
        except Exception as exc:  # a task never fails because its record could not be kept
            log.warning("the activity log was not written (%s)", type(exc).__name__)
        return entry

    def _rotate(self, incoming: int) -> None:
        """Move a full live file aside. A file another program holds stays where it is: the
        live file then grows for a while, so that no entry is lost."""
        try:
            size = self.path.stat().st_size
            if not size or size + incoming <= MAX_BYTES:
                return
            files = log_files(self.path)
            # Up to the first free place only, so a move that fails costs no further history.
            free = next((i for i in range(1, _FILES) if not files[i].exists()), _FILES - 1)
            for i in range(free, 0, -1):
                files[i - 1].replace(files[i])
        except OSError:
            return

    def prune(self, days: int) -> None:
        """Drop entries older than ``days``; 0 keeps them all. A file another program holds is
        left for next time."""
        if days <= 0:
            return
        before = datetime.now(UTC) - timedelta(days=days)
        cutoff = before.isoformat(timespec="seconds").encode()
        for path in reversed(log_files(self.path)):
            with self._lock:
                try:
                    _drop_older(path, cutoff)
                except OSError:
                    continue

    def clear(self) -> None:
        """Remove the whole log and note that it was cleared. Raises ``OSError`` when a file
        keeps its entries, so the user is never told they are gone when they are not."""
        with self._lock:
            left = []
            files = log_files(self.path)
            for path in [*files, *map(rewrite_file, files)]:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    try:
                        os.truncate(path, 0)  # held open by a reader: empty it instead
                    except OSError:
                        left.append(path.name)
        if left:
            raise OSError(f"{', '.join(left)} could not be cleared: another program has it open")
        self.write("log_cleared")

    def tail(self, n: int = 100) -> list[dict[str, Any]]:
        n = min(500, n)
        if n <= 0:
            return []
        lines: list[str] = []
        room = _MAX_TAIL_BYTES
        with self._lock:
            for path in log_files(self.path):
                if len(lines) >= n or room <= 0:
                    break
                try:
                    with path.open("rb") as file:
                        end = file.seek(0, 2)
                        start = file.seek(max(0, end - room))
                        chunk = file.read(room)
                except OSError:
                    continue
                room -= len(chunk)
                lines[:0] = chunk.decode("utf-8", errors="replace").splitlines()[int(start > 0) :]
        out = []
        for line in lines[-n:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
