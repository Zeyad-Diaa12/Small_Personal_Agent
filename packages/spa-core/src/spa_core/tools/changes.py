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
import difflib
import os
import shutil
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from itertools import islice
from pathlib import Path
from typing import Any

from spa_core.integrations.recycle_bin import Bin, RecycleFailed, default_bin
from spa_core.shared.paths import file_version, is_inside, plain_local_path
from spa_core.tools.base import ToolFailed, absolute_path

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
    journal_id: str = ""
    pending: bool = False
    canceled: bool = False
    prior_size: int | None = None
    prior_mtime_ns: int | None = None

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
        self._on_change(change)
        if change.journal_id:
            for index, previous in enumerate(self.changes):
                if previous.journal_id == change.journal_id:
                    if change.canceled:
                        del self.changes[index]
                    else:
                        self.changes[index] = change
                    return
        if not change.canceled:
            self.changes.append(change)

    @property
    def undoable(self) -> bool:
        return any(c.kind in UNDOABLE for c in self.changes)


_journal: ContextVar[Journal | None] = ContextVar("spa_journal", default=None)
_no_overwrite: ContextVar[bool] = ContextVar("spa_no_overwrite", default=False)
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


@contextlib.contextmanager
def no_overwrites() -> Iterator[None]:
    token = _no_overwrite.set(True)
    try:
        yield
    finally:
        _no_overwrite.reset(token)


def no_overwrite() -> bool:
    return _no_overwrite.get()


def verify_source(source: Path, expected: str | None) -> None:
    if expected and file_version(source.stat(follow_symlinks=False)) != expected:
        raise ToolFailed(
            "The file changed after the automation observed it.", kind="VERIFICATION_FAILED"
        )


def _rename_observed(source: Path, destination: Path, expected: str) -> None:
    """Hold the Windows file against writes and replacement throughout check and rename."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes as ct
    from ctypes import wintypes as win

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [
        win.LPCWSTR,
        win.DWORD,
        win.DWORD,
        win.LPVOID,
        win.DWORD,
        win.DWORD,
        win.HANDLE,
    ]
    open_file.restype = win.HANDLE
    rename = kernel.SetFileInformationByHandle
    rename.argtypes = [win.HANDLE, ct.c_int, win.LPVOID, win.DWORD]
    rename.restype = win.BOOL
    kernel.CloseHandle.argtypes = [win.HANDLE]
    name = str(destination).encode("utf-16-le")

    class RenameInfo(ct.Structure):
        _fields_ = [
            ("replace", win.DWORD),
            ("root", win.HANDLE),
            ("length", win.DWORD),
            ("name", ct.c_ubyte * (len(name) + 2)),
        ]

    info = RenameInfo()
    info.length = len(name)
    info.name[: len(name)] = name
    # DELETE | FILE_READ_ATTRIBUTES, share read only, OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle = open_file(str(source), 0x10080, 1, None, 3, 0x200000, None)
    if handle == win.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        verify_source(source, expected)
        if not plain_local_path(destination) or not plain_local_path(source):
            raise ToolFailed("The automation paths changed.", kind="VERIFICATION_FAILED")
        if not rename(handle, 3, ct.byref(info), ct.sizeof(info)):  # FileRenameInfo
            raise ct.WinError(ct.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def move_new_file(source: Path, destination: Path, expected: str | None = None) -> None:
    """Move a single file without replacing a destination or falling back to a copy."""
    if not plain_local_path(source) or not plain_local_path(destination) or not source.is_file():
        raise ToolFailed(
            "Error: the move paths changed or the source is no longer a file.",
            kind="VERIFICATION_FAILED",
        )
    if source.drive.casefold() != destination.drive.casefold() or (
        source.stat().st_dev != destination.parent.stat().st_dev
    ):
        raise ToolFailed(
            "Error: the move must stay on the same filesystem volume.", kind="PERMISSION_OR_LOCKED"
        )
    size, mtime = fingerprint(source)
    intent = Change(
        "moved", str(source), to=str(destination), size=size, mtime_ns=mtime,
        journal_id=uuid.uuid4().hex, pending=True,
    )  # fmt: skip
    _note(intent)
    try:
        verify_source(source, expected)
        if os.name == "nt" and expected:
            _rename_observed(source, destination, expected)
        elif os.name == "nt":
            source.rename(destination)  # Windows rejects an existing destination atomically.
        else:
            os.link(source, destination, follow_symlinks=False)
            try:
                source.unlink()
            except OSError:
                try:
                    destination.unlink()
                except OSError:
                    created(destination)
                raise
    except (OSError, ToolFailed, ValueError):
        _note(replace(intent, pending=False, canceled=True))
        raise
    _note(replace(intent, pending=False))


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
        raise ToolFailed(
            f"Error: {exc} Nothing was changed.", kind="PERMISSION_OR_LOCKED", target=path.name
        ) from exc


def remove(path: Path) -> bool:
    """Delete a file: to the Recycle Bin where its drive has one, else for good. Returns whether
    the deletion can be undone."""
    prior_size, prior_mtime = fingerprint(path)
    record = _set_aside(path)
    if record:
        deleted = Change(
            "deleted", str(path), record=record, prior_size=prior_size, prior_mtime_ns=prior_mtime
        )
        try:
            _note(deleted)
        except BaseException:
            recycle_bin().restore(record, path)
            raise
        return True
    intent = Change("permanent", str(path), journal_id=uuid.uuid4().hex, pending=True)
    _note(intent)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _note(replace(intent, pending=False, canceled=True))
        raise
    _note(replace(intent, pending=False))
    return False


@contextlib.contextmanager
def writing(path: Path, *, moved_from: Path | None = None) -> Iterator[None]:
    """Around a call that puts a file at ``path`` (writing, copying, moving, extracting). A file
    already there goes to the Recycle Bin first; if the call then fails, it is put back."""
    intent = move = None
    if no_overwrite() and (not plain_local_path(path) or path.exists()):
        raise ToolFailed(
            f"Error: {path} already exists or has been redirected.",
            kind="VERIFICATION_FAILED",
            target=path.name,
        )
    if path.is_file():
        prior_size, prior_mtime = fingerprint(path)
        record = _set_aside(path)
        intent = Change(
            "overwritten" if record else "permanent",
            str(path), record=record or "", journal_id=uuid.uuid4().hex, pending=True,
            prior_size=prior_size, prior_mtime_ns=prior_mtime,
        )  # fmt: skip
        try:
            _note(intent)
        except BaseException:
            if record:
                recycle_bin().restore(record, path)
            raise
    try:
        if intent is not None and moved_from is not None:
            size, mtime = fingerprint(moved_from)
            move = Change(
                "moved", str(moved_from), to=str(path), size=size, mtime_ns=mtime,
                folder=moved_from.is_dir(), journal_id=uuid.uuid4().hex, pending=True,
            )  # fmt: skip
            _note(move)
        yield
    except BaseException:
        # A failed transfer may have left its destination in place. Keep its intent unless
        # the original is still present and there is no destination to reverse.
        move_untouched = moved_from is not None and moved_from.exists() and not path.exists()
        if intent and intent.record and not path.exists():
            try:
                recycle_bin().restore(intent.record, path)
            except OSError:
                pass  # The intent still points to the old file for a later Undo.
            else:
                _note(replace(intent, pending=False, canceled=True))
        if move and move_untouched:
            _note(replace(move, pending=False, canceled=True))
        raise
    size, mtime = fingerprint(path)
    folder = path.is_dir()
    if intent:
        _note(replace(intent, pending=False, size=size, mtime_ns=mtime))
    if move:
        _note(replace(move, pending=False, size=size, mtime_ns=mtime, folder=folder))
    elif moved_from is not None:
        _note(
            Change("moved", str(moved_from), to=str(path), size=size, mtime_ns=mtime, folder=folder)
        )
    elif intent is None:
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


def preview_change(
    tool_name: str, args: dict[str, Any], allowed_folders: Iterable[str | Path]
) -> dict[str, Any] | None:
    """Read a bounded preview of a supported change under the allowed roots."""
    if tool_name not in {"write_file", "append_to_file", "move_file", "copy_file", "delete_file"}:
        return None
    try:
        roots = tuple(Path(folder).expanduser() for folder in allowed_folders)
        transfer = tool_name in {"move_file", "copy_file"}
        named_path = absolute_path(args["source" if transfer else "path"])
        path = named_path.resolve()
        if not any(is_inside(path, root) for root in roots):
            return None
        if transfer:
            dest = absolute_path(args["destination"]).resolve()
            if dest.is_dir() and not args.get("_prepared"):
                dest = (dest / named_path.name).resolve()
            if not any(is_inside(dest, root) for root in roots) or not path.exists():
                return None
            if tool_name == "move_file":
                summary = f"Move to {dest}."
                if dest.is_file():
                    summary += " Replaces an existing file."
                return {"kind": "moved", "path": str(path), "diff_lines": [], "summary": summary}
            if not dest.is_file():
                return None
            return _preview_text(dest, "overwritten", "Replace with a copy.", _read_preview(path))
        if not path.is_file():
            return None
        if tool_name == "delete_file":
            return _preview_text(path, "deleted", "Delete this file.", "")
        if tool_name == "append_to_file":
            before = _read_preview(path)
            after = None if before is None else before + args["text"]
        else:
            after = args["content"]
        return _preview_text(path, "overwritten", "Replace the file contents.", after)
    except (KeyError, OSError, RuntimeError, ToolFailed, TypeError, ValueError):
        return None


MAX_PREVIEW_CHARS = 32_768
MAX_PREVIEW_LINES = 20


def _read_preview(path: Path) -> str | None:
    try:
        if not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(MAX_PREVIEW_CHARS + 1)
        if len(data) <= MAX_PREVIEW_CHARS and b"\0" not in data:
            return data.decode("utf-8")
    except (OSError, UnicodeError):
        pass
    return None


def _preview_text(path: Path, kind: str, summary: str, after: str | None) -> dict[str, Any]:
    before = _read_preview(path)
    lines: list[str] = []
    if before is None or after is None or len(after) > MAX_PREVIEW_CHARS:
        summary += " A text diff is unavailable."
    else:
        diff = difflib.unified_diff(
            before.replace("\r\n", "\n").splitlines(keepends=True),
            after.replace("\r\n", "\n").splitlines(keepends=True),
            fromfile="before", tofile="after", lineterm="", n=1,
        )  # fmt: skip
        for line in islice(diff, MAX_PREVIEW_LINES + 1):
            if len(lines) == MAX_PREVIEW_LINES:
                lines[-1] = "… (more lines)"
                break
            line = line.removesuffix("\n")
            lines.append(line if len(line) <= 240 else line[:239] + "…")
    return {"kind": kind, "path": str(path), "diff_lines": lines, "summary": summary}


# ---- undo --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class UndoResult:
    undone: list[Change]
    skipped: list[tuple[Change, str]]  # the change and why it was left as it is


def undo(
    changes: list[Change], *, on_resolved: Callable[[int], None] = lambda index: None
) -> UndoResult:
    """Reverse ``changes``, newest first. A change whose file changed since, or that cannot be
    reversed, is skipped with the reason; nothing the user made later is ever overwritten."""
    undone: list[Change] = []
    skipped: list[tuple[Change, str]] = []
    blocked: set[Path] = set()
    for index in range(len(changes) - 1, -1, -1):
        change = changes[index]
        paths = {Path(change.path)}
        if change.to:
            paths.add(Path(change.to))
        why: str | None = "a later change on this path could not be undone"
        if paths.isdisjoint(blocked):
            try:
                why = _reverse(change)
            except OSError as exc:
                why = f"Windows refused: {exc.strerror or exc}"
        if why:
            skipped.append((change, why))
            if change.kind in UNDOABLE:
                blocked.update(paths)
            continue
        on_resolved(index)
        if why == "":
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
            if fingerprint(path) == (c.size, c.mtime_ns) and path.exists():
                return None  # already restored before a previous Undo could record progress
            return f"it is no longer at {to}"
        if not _matches(to, c) or (c.pending and fingerprint(to) != (c.size, c.mtime_ns)):
            return "it changed after SPA moved it"
        if path.exists():
            return "something else has its old name now"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(to, path)
        return ""
    if c.kind in ("deleted", "overwritten"):
        if not rb.holds(c.record):
            if c.prior_size is not None and fingerprint(path) == (c.prior_size, c.prior_mtime_ns):
                return None
            return "it is no longer in the Recycle Bin"
        newer = ""
        if path.exists():
            if c.kind == "deleted":
                return "another file has its name now"
            if not _matches(path, c):
                return "it changed after SPA replaced it"
            if not rb.can_recycle(path):
                return "SPA could not set the newer version aside"
            newer = rb.recycle(path)
        try:
            rb.restore(c.record, path)
        except OSError as exc:
            if newer and not path.exists():
                try:
                    rb.restore(newer, path)
                except OSError as rollback:
                    raise OSError(
                        f"{exc}; the newer version is still in the Recycle Bin ({rollback})"
                    ) from exc
            raise
        return ""
    return f"unknown change {c.kind!r}"
