"""Folder watches (ADR-0060): files added or changed, by name pattern, without the model.

Only folders inside the user's allowed folders, never a secret place, SPA's own data or a
protected system folder. The target is checked when the watch is made and before every check,
on the path as written and as resolved, so a link cannot lead a watch elsewhere.

Unfinished downloads (``.part``, ``.crdownload``, ``.tmp``, ``.partial``) and Office lock files
(``~$…``) are never reported, and a file is reported only once two checks in a row see it
unchanged. One check reports every settled file, up to ``MAX_BATCH``, in ``evidence["files"]``.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from spa_core.config.store import data_dir
from spa_core.policy.paths import is_secret, is_sensitive_file, off_limits_folders
from spa_core.services.sensors.base import Reading, SensorError, TargetRefused, fingerprint
from spa_core.shared.paths import file_version

MAX_ENTRIES = 2000  # the cursor is stored as JSON; a bigger folder is cut here
MAX_DEPTH = 4
MAX_LISTED = 20
MAX_BATCH = 20  # files reported by one check; the rest wait, settled, for the next one
EVENTS = ("added", "changed", "any")
# Files still being written by a browser, a sync client or an Office app: never reported.
TEMP_SUFFIXES = (".part", ".crdownload", ".tmp", ".partial")
TEMP_PREFIXES = ("~$",)


def is_temporary(name: str) -> bool:
    """Whether ``name`` is an unfinished download or an Office lock file (any case)."""
    folded = name.casefold()
    return folded.endswith(TEMP_SUFFIXES) or folded.startswith(TEMP_PREFIXES)


def _stamps(value: Any) -> dict[str, list[int]]:
    """A ``{rel: [size, mtime_ns]}`` map from a stored cursor, dropping anything malformed."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, list[int]] = {}
    for key, stamp in value.items():
        if (
            isinstance(key, str)
            and isinstance(stamp, list | tuple)
            and len(stamp) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in stamp)
        ):
            out[key] = [int(stamp[0]), int(stamp[1])]
    return out


def _under(path: Path, folder: Path) -> bool:
    a = os.path.normcase(os.path.normpath(path))
    b = os.path.normcase(os.path.normpath(folder))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def _is_nonlocal(raw: str) -> bool:
    """Whether ``raw`` is a UNC share or Windows device path that could touch the network."""
    return raw.startswith(("\\\\", "//"))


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
        cleaned = raw.strip()
        if _is_nonlocal(cleaned):
            raise TargetRefused("SPA only watches local folders, not network or device paths.")
        path = Path(cleaned).expanduser()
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
        allowed = [Path(f).expanduser() for f in self._allowed() if f and not _is_nonlocal(f)]
        own = self._own_data()
        forbidden = self._forbidden()
        # Check the written path lexically BEFORE resolve() so rejected paths are never touched.
        if is_secret(path):
            raise TargetRefused("SPA never watches a folder that holds secrets.")
        if _under(path, own) or _under(own, path):
            raise TargetRefused("SPA does not watch its own data folder.")
        if any(_under(path, f) for f in forbidden):
            raise TargetRefused("SPA does not watch protected system or other users' folders.")
        if not any(_under(path, f) for f in allowed):
            raise TargetRefused(
                "SPA only watches folders inside the allowed folders (Settings > Files)."
            )
        try:
            resolved = path.resolve(strict=False)
        except OSError as exc:
            raise TargetRefused("SPA cannot read that folder's path.") from exc
        if _is_nonlocal(str(resolved)):
            raise TargetRefused("SPA only watches local folders, not network or device paths.")
        if is_secret(resolved):
            raise TargetRefused("SPA never watches a folder that holds secrets.")
        if _under(resolved, own) or _under(own, resolved):
            raise TargetRefused("SPA does not watch its own data folder.")
        if any(_under(resolved, f) for f in forbidden):
            raise TargetRefused("SPA does not watch protected system or other users' folders.")
        if not any(
            _under(resolved, f) or _under(resolved, f.resolve(strict=False)) for f in allowed
        ):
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
            except OSError as exc:
                raise SensorError("Could not read the watched folder.") from exc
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
                    if is_temporary(entry.name):
                        continue  # still being written: its final name comes later
                    entry_path = Path(entry.path)
                    if is_secret(entry_path) or is_sensitive_file(entry_path):
                        continue  # never expose secret or key files in watch evidence
                except OSError:
                    continue
                rel = entry_path.relative_to(root).as_posix()
                files[rel] = [int(info.st_size), int(info.st_mtime_ns)]
        return files

    def check(
        self, target: dict[str, Any], predicate: dict[str, Any], cursor: Any, now: datetime
    ) -> Reading:
        """Report files added or changed since the last report, once they have settled.

        A file counts only when two checks in a row see the same size and modification
        time, so a download or a copy still being written is never reported half done. The
        cursor keeps ``files`` (what was reported or seen at the baseline) and ``pending``
        (what was seen once and waits for the next check).
        """
        files = self.snapshot(target)
        if not isinstance(cursor, dict) or not isinstance(cursor.get("files"), dict):
            return Reading(changed=False, cursor={"files": files, "pending": {}})  # baseline
        known = _stamps(cursor.get("files"))
        waiting = _stamps(cursor.get("pending"))
        on = predicate.get("on", "added")
        acknowledged = {k: v for k, v in known.items() if k in files}  # deleted ones go
        pending: dict[str, list[int]] = {}
        settled: list[tuple[str, str]] = []  # (rel, "added" | "changed")
        for rel, stamp in files.items():
            before = known.get(rel)
            if before == stamp:
                continue
            if waiting.get(rel) != stamp:
                pending[rel] = stamp  # first sight of this state: wait one more check
                continue
            event = "added" if before is None else "changed"
            if on in (event, "any"):
                settled.append((rel, event))
            else:
                acknowledged[rel] = stamp  # settled, but not what this watch looks for
        settled.sort()
        picked, later = settled[:MAX_BATCH], settled[MAX_BATCH:]
        for rel, _ in picked:
            acknowledged[rel] = files[rel]
        for rel, _ in later:
            pending[rel] = files[rel]  # still settled next time: reported then
        new_cursor = {"files": acknowledged, "pending": pending}
        if not picked:
            return Reading(changed=False, cursor=new_cursor)
        root = self.folder(target)
        name = root.name or str(root)
        verb = "new" if on == "added" else "changed" if on == "changed" else "new or changed"
        rels = [rel for rel, _ in picked]
        added = [rel for rel, event in picked if event == "added"]
        changed = [rel for rel, event in picked if event == "changed"]
        count = len(picked)
        shown = rels[:MAX_LISTED]
        summary = ", ".join(shown) + (
            f" and {count - len(shown)} more" if count > len(shown) else ""
        )
        batch = [self._entry(root, rel, event, files[rel]) for rel, event in picked]
        first = batch[0]
        evidence: dict[str, Any] = {
            "folder": str(root),
            "added": added[:MAX_LISTED],
            "changed": changed[:MAX_LISTED],
            "count": count,
            "files": batch,
            "file": first["file"],
            "path": first["path"],
            "name": first["filename"],
            "filename": first["filename"],
            "file_name": first["file_name"],
            "rel": first["rel"],
        }
        if later:
            evidence["more_waiting"] = len(later)
        return Reading(
            changed=True,
            cursor=new_cursor,
            fingerprint=fingerprint("folder", str(root), [(k, files[k]) for k in rels]),
            title=f"{count} {verb} file{'s' if count != 1 else ''} in {name}",
            summary=summary,
            source_label=f"Folder {name}",
            evidence=evidence,
        )

    @staticmethod
    def _entry(root: Path, rel: str, event: str, stamp: list[int]) -> dict[str, Any]:
        """One reported file, with every name the routines and older callers use."""
        full = str(root / rel)
        base = Path(rel).name
        try:
            info = Path(full).stat(follow_symlinks=False)
            version = file_version(info)
        except (OSError, ValueError) as exc:
            raise SensorError("The file changed while checking it.") from exc
        if [info.st_size, info.st_mtime_ns] != stamp:
            raise SensorError("The file is still changing.")
        return {
            "source_version": version,
            "path": full,
            "file": full,
            "name": base,
            "filename": base,
            "file_name": base,
            "rel": rel,
            "event": event,
            "size": stamp[0],
            "fingerprint": fingerprint("folder-file", str(root), rel, stamp),
        }
