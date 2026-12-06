"""The file changes SPA's own tools make, so a task can be undone (ADR-0045).

A file SPA deletes or replaces goes to the Recycle Bin first, where the drive has one. Each
change is noted in the running task's ``Journal`` (set by the agent around every tool call),
with a fingerprint of what SPA left behind. ``undo`` reverses a task's changes, newest first,
and skips any file that changed since, so it never overwrites the user's later work.

Only SPA's built-in file tools note changes. Commands, scripts, apps, the browser and MCP tools
can change files too, but SPA cannot see what they did; the task report names them instead.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from spa_core.integrations.recycle_bin import Bin, RecycleFailed, default_bin
from spa_core.tools.base import ToolFailed

# What a change was: "created", "moved", "deleted" or "overwritten" can be undone;
# "permanent" (deleted or replaced on a drive without a Recycle Bin) cannot.
UNDOABLE = frozenset({"created", "moved", "deleted", "overwritten"})


@dataclass(frozen=True)
class Change:
    kind: str
    path: str
    to: str = ""  # where a moved file went
    record: str = ""  # the Recycle Bin record of the file SPA deleted or replaced
    size: int | None = None  # fingerprint of what SPA left behind (at ``to`` for a move)
    mtime_ns: int | None = None
    folder: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Change:
        fields = Change.__dataclass_fields__
        return Change(**{k: v for k, v in d.items() if k in fields})

    def summary(self) -> dict[str, Any]:
        """What the task report shows: never the Recycle Bin's internal names."""
        return {"kind": self.kind, "path": self.path, "to": self.to, "folder": self.folder}


class Journal:
    """The changes of one task; ``on_change`` stores each one as it happens."""

    def __init__(self, on_change: Callable[[Change], None] = lambda c: None) -> None:
        self.changes: list[Change] = []
        self._on_change = on_change

    def add(self, change: Change) -> None:
        self.changes.append(change)
        self._on_change(change)

    @property
    def undoable(self) -> bool:
        return any(c.kind in UNDOABLE for c in self.changes)


_journal: ContextVar[Journal | None] = ContextVar("spa_journal", default=None)
_bin: list[Bin] = [default_bin()]


def recycle_bin() -> Bin:
    return _bin[0]


def use_bin(new: Bin) -> Bin:
    """Swap the Recycle Bin (tests use a folder); returns the one it replaced."""
    old, _bin[0] = _bin[0], new
    return old


@contextlib.contextmanager
def recording(journal: Journal) -> Iterator[Journal]:
    """Note the file changes of the tool calls made inside this block in ``journal``."""
    token = _journal.set(journal)
    try:
        yield journal
    finally:
        _journal.reset(token)


def _note(change: Change) -> None:
    journal = _journal.get()
    if journal is not None:
        journal.add(change)


def fingerprint(path: Path) -> tuple[int | None, int | None]:
    try:
        st = path.stat()
    except OSError:
        return None, None
    return st.st_size, st.st_mtime_ns


def _matches(path: Path, change: Change) -> bool:
    if change.folder:
        return path.is_dir()
    return path.is_file() and fingerprint(path) == (change.size, change.mtime_ns)


def recyclable(*keys: str) -> Callable[[dict[str, Any]], bool | None]:
    """For a call that deletes or replaces a file named in ``keys``: whether that file would go
    to the Recycle Bin (the approval card says so), or None when it replaces nothing."""

    def check(a: dict[str, Any]) -> bool | None:
        for key in keys:
            if key not in a:
                continue
            p = Path(str(a[key])).expanduser()
            if key == "destination" and p.is_dir() and "source" in a:
                p = p / Path(str(a["source"])).name
            if p.is_file():
                return recycle_bin().can_recycle(p)
        return None

    return check


def _set_aside(path: Path) -> str | None:
    """Move an existing file to the Recycle Bin before SPA deletes or replaces it. Returns the
    record, or None when the drive has no Recycle Bin (or Windows erased the file after all)."""
    rb = recycle_bin()
    if not rb.can_recycle(path):
        return None
    try:
        return rb.recycle(path) or None
    except RecycleFailed as exc:
        raise ToolFailed(f"Error: {exc} Nothing was changed.") from exc


def remove(path: Path) -> bool:
    """Delete a file: to the Recycle Bin where its drive has one, else for good. Returns whether
    the deletion can be undone."""
    record = _set_aside(path)
    if record is None and path.exists():
        path.unlink()
    _note(Change("deleted", str(path), record=record) if record else Change("permanent", str(path)))
    return record is not None


@contextlib.contextmanager
def writing(path: Path, *, moved_from: Path | None = None) -> Iterator[None]:
    """Around a call that puts a file at ``path`` (writing, copying, moving, extracting). A file
    already there goes to the Recycle Bin first; if the call then fails, it is put back."""
    replaced = path.is_file()
    record = _set_aside(path) if replaced else None
    try:
        yield
    except BaseException:
        if record and not path.exists():
            with contextlib.suppress(OSError):
                recycle_bin().restore(record, path)
        raise
    size, mtime = fingerprint(path)
    folder = path.is_dir()
    if replaced:
        kind = "overwritten" if record else "permanent"
        _note(Change(kind, str(path), record=record or "", size=size, mtime_ns=mtime))
    if moved_from is not None:
        _note(
            Change("moved", str(moved_from), to=str(path), size=size, mtime_ns=mtime, folder=folder)
        )
    elif not replaced:
        _note(Change("created", str(path), size=size, mtime_ns=mtime, folder=folder))


def created(path: Path) -> None:
    """A new file or folder a tool made by other means (extracting an archive)."""
    size, mtime = fingerprint(path)
    _note(Change("created", str(path), size=size, mtime_ns=mtime, folder=path.is_dir()))


def make_folders(path: Path) -> None:
    """Create ``path`` and any missing parents, noting each new folder."""
    missing = [p for p in (path, *path.parents) if not p.exists()]
    path.mkdir(parents=True, exist_ok=True)
    for folder in reversed(missing):  # outermost first, so undo removes the innermost first
        created(folder)


# ---- undo --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class UndoResult:
    undone: list[Change]
    skipped: list[tuple[Change, str]]  # the change and why it was left as it is


def undo(changes: list[Change]) -> UndoResult:
    """Reverse ``changes``, newest first. A change whose file changed since, or that cannot be
    reversed, is skipped with the reason; nothing the user made later is ever overwritten."""
    undone: list[Change] = []
    skipped: list[tuple[Change, str]] = []
    for change in reversed(changes):
        try:
            why = _reverse(change)
        except OSError as exc:
            why = f"Windows refused: {exc.strerror or exc}"
        if why is None:
            continue  # nothing left to do (already gone)
        if why:
            skipped.append((change, why))
        else:
            undone.append(change)
    return UndoResult(undone, skipped)


def _reverse(c: Change) -> str | None:
    """ "" when reversed, a reason when skipped, None when there was nothing to do."""
    path = Path(c.path)
    rb = recycle_bin()
    if c.kind == "permanent":
        return "it was deleted or replaced for good: its drive has no Recycle Bin"
    if c.kind == "created":
        if not path.exists():
            return None
        if not _matches(path, c):
            return "it changed after SPA made it"
        if c.folder:
            if any(path.iterdir()):
                return "the folder is not empty"
            path.rmdir()
        elif rb.can_recycle(path):
            rb.recycle(path)
        else:
            path.unlink()
        return ""
    if c.kind == "moved":
        to = Path(c.to)
        if not to.exists():
            return f"it is no longer at {to}"
        if not _matches(to, c):
            return "it changed after SPA moved it"
        if path.exists():
            return "something else has its old name now"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(to, path)
        return ""
    if c.kind in ("deleted", "overwritten"):
        if not rb.holds(c.record):
            return "it is no longer in the Recycle Bin"
        if path.exists():
            if c.kind == "deleted":
                return "another file has its name now"
            if not _matches(path, c):
                return "it changed after SPA replaced it"
            if not rb.can_recycle(path):
                return "SPA could not set the newer version aside"
            rb.recycle(path)
        rb.restore(c.record, path)
        return ""
    return f"unknown change {c.kind!r}"
