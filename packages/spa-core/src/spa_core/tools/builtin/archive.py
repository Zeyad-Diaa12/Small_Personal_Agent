"""Built-in zip tools. Extraction never writes outside the target folder, never overwrites a
file, and stops at fixed size limits (zip bombs)."""

from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from spa_core.tools import changes
from spa_core.tools.base import (
    Tool,
    ToolFailed,
    absolute_path,
    arg_paths,
    finish_staged_file,
    object_schema,
    riskier_if_exists,
    text_param,
    tool,
)

MAX_ZIP_INPUT_BYTES = 500 * 1024**2
MAX_UNZIP_BYTES = 1024**3
MAX_UNZIP_MEMBERS = 10_000


def _zip_plan(a: dict[str, Any]) -> dict[str, Any]:
    sources = [absolute_path(str(p)) for p in a["paths"]]
    dest = absolute_path(str(a["destination"]))
    if dest.suffix.lower() != ".zip":
        dest = dest.with_suffix(".zip")
    dest = dest.resolve()
    files: list[tuple[Path, str]] = []
    for src in sources:
        if not src.exists():
            raise ToolFailed(f"Error: {src} does not exist.", kind="NOT_FOUND", target=src.name)
        for path in src.rglob("*") if src.is_dir() else (src,):
            if path.is_file() and path.resolve() != dest:
                name = str(path.relative_to(src.parent))
                files.append((path.resolve(), name))
                if len(files) > MAX_UNZIP_MEMBERS:
                    raise ToolFailed(
                        "Error: too many files to archive.", kind="PERMISSION_OR_LOCKED"
                    )
    return {**a, "destination": str(dest), "_files": files, "_overwrite": dest.is_file()}


def _zip_files(a: dict[str, Any]) -> str:
    if "_files" not in a:
        a = _zip_plan(a)
    dest = Path(a["destination"])
    files = a["_files"]
    total = sum(f.stat().st_size for f, _ in files)
    if total > MAX_ZIP_INPUT_BYTES:
        raise ToolFailed(
            f"Error: that is {total / 1024**2:.0f} MB; the limit is 500 MB.",
            kind="PERMISSION_OR_LOCKED",
        )
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stash:
        part = Path(stash.name)
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for source, name in files:
                z.write(source, name)
        if dest.exists() and not a["_overwrite"]:
            raise ToolFailed(
                f"Error: {dest} appeared after the check. Nothing was changed.",
                kind="VERIFICATION_FAILED",
                target=dest.name,
            )
        with changes.writing(dest):  # an older .zip of that name goes to the Recycle Bin
            finish_staged_file(part, dest, replace=False)
    finally:
        part.unlink(missing_ok=True)
    return f"Created {dest} with {len(files)} files."


def _unzip_plan(a: dict[str, Any]) -> dict[str, Any]:
    archive = absolute_path(str(a["archive"])).resolve()
    root = absolute_path(str(a["destination"])).resolve()
    if not zipfile.is_zipfile(archive):
        raise ToolFailed(
            f"Error: {archive} is not a zip file.", kind="INVALID_ARGS", target=archive.name
        )
    with zipfile.ZipFile(archive) as z:
        members = [m for m in z.infolist() if not m.is_dir()]
    if len(members) > MAX_UNZIP_MEMBERS:
        raise ToolFailed(
            f"Error: the archive has more than {MAX_UNZIP_MEMBERS} files.",
            kind="PERMISSION_OR_LOCKED",
        )
    if sum(m.file_size for m in members) > MAX_UNZIP_BYTES:
        raise ToolFailed(
            "Error: the archive unpacks to more than 1 GB.", kind="PERMISSION_OR_LOCKED"
        )
    targets: set[Path] = set()
    plan: list[tuple[zipfile.ZipInfo, Path]] = []
    for member in members:
        target = (root / member.filename).resolve()
        if target == root or not target.is_relative_to(root):
            raise ToolFailed(
                f"Error: the archive tries to write outside the folder ({member.filename}).",
                kind="PERMISSION_OR_LOCKED",
            )
        if target.exists() or target in targets:
            raise ToolFailed(
                f"Error: {target} would be overwritten. Choose an empty folder.",
                kind="PERMISSION_OR_LOCKED",
                target=target.name,
            )
        targets.add(target)
        plan.append((member, target))
    return {**a, "archive": str(archive), "destination": str(root), "_members": plan}


def _unzip(a: dict[str, Any]) -> str:
    if "_members" not in a:
        a = _unzip_plan(a)
    created: list[Path] = []
    folders: list[Path] = []  # the folders extraction made, outermost first
    try:
        with zipfile.ZipFile(a["archive"]) as z:
            for member, target in a["_members"]:
                if target.resolve() != target:
                    raise ToolFailed(
                        "Error: the extraction destination changed.", kind="VERIFICATION_FAILED"
                    )
                missing = [p for p in (target.parent, *target.parent.parents) if not p.exists()]
                target.parent.mkdir(parents=True, exist_ok=True)
                folders.extend(reversed(missing))
                with z.open(member) as src, target.open("xb") as out:
                    created.append(target)
                    shutil.copyfileobj(src, out, length=1024 * 1024)
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
    for path in [*folders, *created]:  # undo removes the files, then the empty folders
        changes.created(path)
    return f"Extracted {len(created)} files into {a['destination']}."


def archive_tools() -> list[Tool]:
    return [
        tool(
            "zip_files",
            "Pack files and folders into a .zip file.",
            object_schema(
                ["paths", "destination"],
                paths={
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Absolute paths.",
                },
                destination=text_param("Path of the .zip to create."),
            ),
            risk="reversible",
            run=_zip_files,
            prepare=_zip_plan,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("destination"),
            reads=lambda a: [*a.get("paths", []), *(str(p) for p, _ in a.get("_files", []))],
            risk_for=riskier_if_exists("destructive", "destination"),
            undoable=changes.recyclable("destination"),
            records_changes=True,
        ),
        tool(
            "unzip",
            "Extract a .zip file into a folder (it never overwrites files).",
            object_schema(
                ["archive", "destination"],
                archive=text_param("Absolute path of the .zip."),
                destination=text_param("Folder to extract into."),
            ),
            risk="reversible",
            run=_unzip,
            prepare=_unzip_plan,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=lambda a: [
                *arg_paths("destination")(a),
                *(str(p) for _, p in a.get("_members", [])),
            ],
            reads=arg_paths("archive"),
            records_changes=True,
        ),
    ]
