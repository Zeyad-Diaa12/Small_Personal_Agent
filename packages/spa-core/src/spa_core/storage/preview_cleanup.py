"""Windows preview data removal. This entry point never follows configured model paths."""

from __future__ import annotations

import contextlib
import shutil
import stat
import sys
from collections.abc import Iterator, Set
from pathlib import Path

from spa_core.storage.audit import all_log_files

CATEGORIES = ("models", "history", "preferences")


@contextlib.contextmanager
def lock_core(folder: Path) -> Iterator[None]:
    """Allow a single core or cleanup operation to write to the data directory."""
    with (folder / "core.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise OSError("Close all SPA windows before removing local data.") from exc
        yield


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _check_root(path: Path) -> None:
    if _is_link(path):
        raise OSError(f"SPA skipped a redirected data folder: {path.name}.")


def _remove(path: Path) -> None:
    # Leave linked folders and files to their owner, even when named like managed data.
    _check_root(path)
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def managed_files(folder: Path, choices: Set[str]) -> list[Path]:
    """What SPA itself writes under its data folder, for the chosen categories. A file that is
    missing here stays on the computer after an uninstall, so a new store is added here too."""
    names = ["connection.json", "connection.tmp"]
    files: list[Path] = []
    if "models" in choices:
        names += ["models", "runtime", "performance.json", "performance.tmp", "speed-test.log"]
    if "history" in choices:
        files += all_log_files(folder / "audit.jsonl")
        names += [f"llama-server{part}.log" for part in ("", "-gpu", "-crash")]
        # The chats, the saved notes, and the automations with their reminders and Inbox.
        names += [
            db + suffix
            for db in ("chats.db", "memory.db", "watches.db")
            for suffix in ("", "-wal", "-shm", "-journal")
        ]
        # The steps SPA learned from the user's tasks (ADR-0061).
        names.append("reflexes.json")
        files += folder.glob(".reflexes-*.tmp")
    if "preferences" in choices:
        # SPA's own browser profiles, one per browser the user may choose (ADR-0042):
        # the user's sign-ins and cookies. The companion keeps its keys in shortcuts.json.
        names += [
            "config.json", "secrets.bin", "secrets.tmp", "web_profile.bin", "web_profile.tmp",
            "shortcuts.json", "shortcuts.json.tmp", "skills",
            "browser", "browser-chrome", "browser-brave",
        ]  # fmt: skip
        files += folder.glob("config.invalid-*.json")
        files += folder.glob("tmp????????.tmp")  # settings whose save was cut off
    return [*(folder / name for name in names), *files]


def remove_preview_data(local: Path, roaming: Path, choices: Set[str]) -> None:
    """Remove only the chosen categories from this user's standard SPA data directories."""
    if not choices:
        return
    folder = local / "SPA"
    browser = [parent / "dev.spa.companion" for parent in dict.fromkeys((local, roaming))]
    _check_root(folder)
    if "preferences" in choices:
        for profile in browser:
            _check_root(profile)

    if folder.is_dir():
        _check_root(folder / "core.lock")
        with lock_core(folder):
            files = managed_files(folder, choices)
            for path in files:
                _check_root(path)
            for path in files:
                _remove(path)
        # A surviving folder may belong to an older installed preview or contain user files.
        if {item.name for item in folder.iterdir()} == {"core.lock"}:
            (folder / "core.lock").unlink()
            folder.rmdir()
    if "preferences" in choices:
        for profile in browser:
            _remove(profile)
