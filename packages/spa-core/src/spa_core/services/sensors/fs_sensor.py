"""Folder watches (ADR-0060): files added or changed, by name pattern, without the model.

Only folders inside the user's allowed folders, never a secret place, SPA's own data or a
protected system folder. The target is checked when the watch is made and before every check,
on the path as written and as resolved, so a link cannot lead a watch elsewhere.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from spa_core.config.store import data_dir
from spa_core.policy.paths import is_secret, off_limits_folders
from spa_core.services.sensors.base import Reading, SensorError, TargetRefused, fingerprint

MAX_ENTRIES = 2000  # the cursor is stored as JSON; a bigger folder is cut here
MAX_DEPTH = 4
MAX_LISTED = 20
EVENTS = ("added", "changed", "any")


def _under(path: Path, folder: Path) -> bool:
    a = os.path.normcase(os.path.normpath(path))
    b = os.path.normcase(os.path.normpath(folder))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


class FolderSensor:
    kind = "folder"

    def __init__(
        self,
        allowed_folders: Callable[[], list[str]],
        *,
        forbidden: Callable[[], list[Path]] = off_limits_folders,
        own_data: Callable[[], Path] = data_dir,
    ) -> None:
        self._allowed = allowed_folders
        self._forbidden = forbidden
        self._own_data = own_data

    # ---- target rules ------------------------------------------------------------------------
    def folder(self, target: dict[str, Any]) -> Path:
        raw = target.get("path")
        if not isinstance(raw, str) or not raw.strip():
            raise TargetRefused("A folder watch needs the folder's full path.")
        path = Path(raw.strip()).expanduser()
        if not path.is_absolute():
            raise TargetRefused("A folder watch needs the folder's full path.")
        return path

    def validate(self, target: dict[str, Any], predicate: dict[str, Any]) -> None:
        path = self.folder(target)
        pattern = target.get("glob", "*")
        if not isinstance(pattern, str) or not pattern or len(pattern) > 100 or "/" in pattern:
            raise TargetRefused("The file pattern must be a name pattern such as *.pdf.")
        if predicate.get("on", "added") not in EVENTS:
            raise TargetRefused("A folder watch looks for added, changed or any files.")
        try:
            resolved = path.resolve(strict=False)
        except OSError as exc:
            raise TargetRefused("SPA cannot read that folder's path.") from exc
        allowed = [Path(f).expanduser() for f in self._allowed() if f]
        own = self._own_data()
        for p in (path, resolved):
            if is_secret(p):
                raise TargetRefused("SPA never watches a folder that holds secrets.")
            if _under(p, own) or _under(own, p):
                raise TargetRefused("SPA does not watch its own data folder.")
            if any(_under(p, f) for f in self._forbidden()):
                raise TargetRefused("SPA does not watch protected system or other users' folders.")
            if not any(_under(p, f) or _under(p, f.resolve(strict=False)) for f in allowed):
                raise TargetRefused(
                    "SPA only watches folders inside the allowed folders (Settings > Files)."
                )

    def egress(self, target: dict[str, Any]) -> dict[str, Any] | None:
        return None

    # ---- the check ---------------------------------------------------------------------------
    def snapshot(self, target: dict[str, Any]) -> dict[str, list[int]]:
        root = self.folder(target)
        pattern = str(target.get("glob", "*"))
        recursive = target.get("recursive") is True
        if not root.is_dir():
            raise SensorError(f"The folder {root.name or root} is not there.")
        files: dict[str, list[int]] = {}
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack and len(files) < MAX_ENTRIES:
            folder, depth = stack.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in sorted(entries, key=lambda e: e.name):
                if len(files) >= MAX_ENTRIES:
                    break
                try:
                    if entry.is_symlink():
                        continue  # a link could lead out of the allowed folder
                    info = entry.stat(follow_symlinks=False)
                    # On Windows, directory junctions are reparse points where is_symlink()
                    # can return False; skip all reparse points and verify resolved target.
                    if getattr(info, "st_file_attributes", 0) & getattr(
                        os.stat_result, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
                    ):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        sub = Path(entry.path)
                        if (
                            recursive
                            and depth < MAX_DEPTH
                            and not is_secret(sub)
                            and _under(sub.resolve(), root)
                        ):
                            stack.append((sub, depth + 1))
                        continue
                    if not fnmatch.fnmatch(entry.name.casefold(), pattern.casefold()):
                        continue
                except OSError:
                    continue
                rel = Path(entry.path).relative_to(root).as_posix()
                files[rel] = [int(info.st_size), int(info.st_mtime_ns)]
        return files

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        files = self.snapshot(target)
        old = cursor.get("files") if isinstance(cursor, dict) else None
        new_cursor = {"files": files}
        if not isinstance(old, dict):
            return Reading(changed=False, cursor=new_cursor)  # the baseline
        on = predicate.get("on", "added")
        added = sorted(k for k in files if k not in old)
        changed = sorted(k for k, v in files.items() if k in old and list(old[k]) != v)
        picked = added if on == "added" else changed if on == "changed" else added + changed
        if not picked:
            return Reading(changed=False, cursor=new_cursor)
        root = self.folder(target)
        name = root.name or str(root)
        verb = "new" if on == "added" else "changed" if on == "changed" else "new or changed"
        count = len(picked)
        shown = picked[:MAX_LISTED]
        summary = ", ".join(shown) + (
            f" and {count - len(shown)} more" if count > len(shown) else ""
        )
        return Reading(
            changed=True,
            cursor=new_cursor,
            fingerprint=fingerprint("folder", str(root), [(k, files[k]) for k in picked]),
            title=f"{count} {verb} file{'s' if count != 1 else ''} in {name}",
            summary=summary,
            source_label=f"Folder {name}",
            evidence={
                "folder": str(root),
                "added": added[:MAX_LISTED],
                "changed": changed[:MAX_LISTED],
                "count": count,
                "file": str(root / picked[0]),
                "file_name": Path(picked[0]).name,
            },
        )
