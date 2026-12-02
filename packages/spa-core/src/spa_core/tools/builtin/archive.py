"""Built-in zip tools. Extraction never writes outside the target folder, never overwrites a
file, and stops at fixed size limits (zip bombs)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from spa_core.tools.base import (
    Tool,
    ToolFailed,
    absolute_path,
    arg_paths,
    object_schema,
    riskier_if_exists,
    text_param,
    tool,
)

MAX_ZIP_INPUT_BYTES = 500 * 1024**2
MAX_UNZIP_BYTES = 1024**3
MAX_UNZIP_MEMBERS = 10_000


def _zip_files(a: dict[str, Any]) -> str:
    sources = [absolute_path(str(p)) for p in a["paths"]]
    dest = absolute_path(str(a["destination"]))
    if dest.suffix.lower() != ".zip":
        dest = dest.with_suffix(".zip")
    if not dest.parent.is_dir():
        raise ToolFailed(f"Error: the folder {dest.parent} does not exist.")
    files: list[tuple[Path, str]] = []
    for src in sources:
        if not src.exists():
            raise ToolFailed(f"Error: {src} does not exist.")
        if src.is_dir():
            files += [(f, str(f.relative_to(src.parent))) for f in src.rglob("*") if f.is_file()]
        else:
            files.append((src, src.name))
    total = sum(f.stat().st_size for f, _ in files)
    if total > MAX_ZIP_INPUT_BYTES:
        raise ToolFailed(f"Error: that is {total / 1024**2:.0f} MB; the limit is 500 MB.")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f, name in files:
            if f.resolve() != dest.resolve():
                z.write(f, name)
    return f"Created {dest} with {len(files)} files."


def _unzip(a: dict[str, Any]) -> str:
    archive = absolute_path(str(a["archive"]))
    dest = absolute_path(str(a["destination"]))
    if not zipfile.is_zipfile(archive):
        raise ToolFailed(f"Error: {archive} is not a zip file.")
    with zipfile.ZipFile(archive) as z:
        members = [m for m in z.infolist() if not m.is_dir()]
        if len(members) > MAX_UNZIP_MEMBERS:
            raise ToolFailed(f"Error: the archive has more than {MAX_UNZIP_MEMBERS} files.")
        if sum(m.file_size for m in members) > MAX_UNZIP_BYTES:
            raise ToolFailed("Error: the archive unpacks to more than 1 GB.")
        root = dest.resolve()
        plan: list[tuple[zipfile.ZipInfo, Path]] = []
        for m in members:
            target = (dest / m.filename).resolve()
            if not target.is_relative_to(root):
                raise ToolFailed(
                    f"Error: the archive tries to write outside the folder ({m.filename})."
                )
            plan.append((m, target))
        existing = [str(t) for _, t in plan if t.exists()]
        if existing:
            raise ToolFailed(
                f"Error: {len(existing)} files would be overwritten, e.g. {existing[0]}. "
                "Choose an empty folder."
            )
        for m, target in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(m) as src, target.open("wb") as out:
                out.write(src.read(MAX_UNZIP_BYTES))
    return f"Extracted {len(plan)} files into {dest}."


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
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("destination"),
            reads=lambda a: [str(p) for p in a.get("paths", [])],
            risk_for=riskier_if_exists("destructive", "destination"),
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
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("destination"),
            reads=arg_paths("archive"),
        ),
    ]
