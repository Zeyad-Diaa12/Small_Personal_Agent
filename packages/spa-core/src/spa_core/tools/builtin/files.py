"""Built-in file tools: list, read, search, write, copy, move and delete files."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from spa_core.shared.paths import plain_local_path
from spa_core.shared.secret_paths import is_secret
from spa_core.shared.text import FUZZY_THRESHOLD, fuzzy_score
from spa_core.tools import changes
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
from spa_core.tools.builtin.documents import NotText, read_text

MAX_READ_CHARS = 12_000  # about 3,000-4,000 tokens


# ---- files ----------------------------------------------------------------------------------
def _left_out(count: int) -> str:
    """The line a listing or search adds for entries ``is_secret`` refuses (ADR-0073)."""
    if not count:
        return ""
    entries = "1 entry that holds" if count == 1 else f"{count} entries that hold"
    was = "was" if count == 1 else "were"
    return f"\n({entries} keys or credentials {was} left out)"


def _walk(base: Path) -> Iterator[tuple[Path, bool]]:
    """Every entry under ``base`` and whether it is refused. Refused folders and links to
    folders are not entered, so nothing behind them is named."""
    stack = [(base, base.resolve())]
    while stack:
        folder, real = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        inner: list[tuple[Path, Path]] = []
        for entry in entries:
            path = folder / entry.name
            link = entry.is_symlink() or entry.is_junction()
            refused = is_secret(real / entry.name, resolve=link)
            yield path, refused
            if not refused and not link and entry.is_dir():
                inner.append((path, real / entry.name))
        stack += reversed(inner)


def _list_files(a: dict[str, Any]) -> str:
    folder = absolute_path(a["path"])
    if not folder.is_dir():
        raise ToolFailed(f"Error: folder not found: {folder}", kind="NOT_FOUND", target=folder.name)
    real = folder.resolve()
    found = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))
    entries = [
        p for p in found
        if not is_secret(real / p.name, resolve=p.is_symlink() or p.is_junction())
    ]  # fmt: skip
    lines = [f"{p.name}{'/' if p.is_dir() else ''}" for p in entries[:500]]
    if len(entries) > 500:
        lines.append(f"... and {len(entries) - 500} more")
    return ("\n".join(lines) or "(empty folder)") + _left_out(len(found) - len(entries))


def _read_file(a: dict[str, Any]) -> str:
    path = absolute_path(a["path"])
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}", kind="NOT_FOUND", target=path.name)
    try:
        text = read_text(path)
    except NotText as exc:
        raise ToolFailed(f"Error: {exc}", kind="ENVIRONMENT_MISSING", target=path.name) from exc
    except OSError as exc:
        raise ToolFailed(
            f"Error: cannot read {path}: {exc.strerror}",
            kind="PERMISSION_OR_LOCKED" if isinstance(exc, PermissionError) else None,
            target=path.name,
        ) from exc
    if not text.strip():
        return "(the file has no text)"
    start = max(0, int(a.get("start") or 0))
    end = start + MAX_READ_CHARS
    part = text[start:end]
    if start or end < len(text):
        more = f" To read on, call read_file again with start={end}." if end < len(text) else ""
        part += f"\n... [characters {start}-{min(end, len(text))} of {len(text)}.{more}]"
    return part


def _search_files(roots: Callable[[], list[str]]) -> Callable[[dict[str, Any]], str]:
    def run(a: dict[str, Any]) -> str:
        query = str(a["query"]).strip()
        words = query.casefold().split()
        bases = [absolute_path(a["folder"])] if a.get("folder") else [Path(r) for r in roots()]
        hits: list[str] = []
        close: list[tuple[float, str]] = []
        left_out = 0
        for base in bases:
            if not base.is_dir():
                continue
            for p, refused in _walk(base):
                if refused:
                    left_out += 1
                    continue
                low = p.name.casefold()
                if all(w in low for w in words):
                    hits.append(str(p))
                    if len(hits) >= 100:
                        found = "\n".join(hits) + "\n... (first 100 matches)"
                        return found + _left_out(left_out)
                elif not hits and words:
                    score = max(fuzzy_score(query, p.stem), fuzzy_score(query, p.name))
                    if score >= FUZZY_THRESHOLD:
                        close.append((score, str(p)))
        if hits:
            found = "\n".join(hits)
        elif close:
            close.sort(key=lambda item: (-round(item[0], 3), item[1].casefold()))
            found = "No exact match. Closest files:\n" + "\n".join(p for _, p in close[:20])
        else:
            found = "No matching files."
        return found + _left_out(left_out)

    return run


def _write_file(a: dict[str, Any]) -> str:
    path = absolute_path(a["path"])
    if not path.parent.is_dir():
        raise ToolFailed(
            f"Error: folder not found: {path.parent}. Create it first.",
            kind="NOT_FOUND",
            target=path.parent.name,
        )
    if changes.no_overwrite():
        if not plain_local_path(path):
            raise ToolFailed("Error: the write path changed.", kind="VERIFICATION_FAILED")
        file = path.open("x", encoding="utf-8")
        try:
            with file:
                file.write(a["content"])
        finally:
            changes.created(path)
        return f"Wrote {len(a['content'])} characters to {path}."
    with changes.writing(path):
        path.write_text(a["content"], encoding="utf-8")
    return f"Wrote {len(a['content'])} characters to {path}."


def _append_to_file(a: dict[str, Any]) -> str:
    path = absolute_path(a["path"])
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}", kind="NOT_FOUND", target=path.name)
    old = path.read_bytes()
    # The line endings of this system, as appending in text mode wrote them.
    text = a["text"].replace("\r\n", "\n").replace("\n", os.linesep)
    with changes.writing(path):  # the old version goes to the Recycle Bin, so undo has it
        path.write_bytes(old + text.encode("utf-8"))
    return f"Appended to {path}."


def _create_folder(a: dict[str, Any]) -> str:
    path = absolute_path(a["path"])
    changes.make_folders(path)
    return f"Folder ready: {path}"


def _target(a: dict[str, Any]) -> tuple[Path, Path]:
    source, dest = absolute_path(a["source"]), absolute_path(a["destination"])
    if not source.exists():
        raise ToolFailed(f"Error: not found: {source}", kind="NOT_FOUND", target=source.name)
    if dest.is_dir():
        dest = dest / source.name
    if not dest.parent.is_dir():
        raise ToolFailed(
            f"Error: folder not found: {dest.parent}", kind="NOT_FOUND", target=dest.parent.name
        )
    return source, dest


def _file_transfer(a: dict[str, Any]) -> dict[str, Any]:
    source, dest = _target(a)
    # A credential file may be known by the folders above it, which a move would change.
    if source.is_dir() and any(refused for _, refused in _walk(source.resolve())):
        raise ToolFailed(
            "Error: that folder holds keys or credentials, so it stays where it is.",
            kind="PERMISSION_OR_LOCKED",
        )
    return {
        **a,
        "source": str(source.resolve()),
        "destination": str(dest.resolve()),
        "_prepared": True,
    }


def _transfer_paths(a: dict[str, Any]) -> tuple[Path, Path]:
    if not a.get("_prepared"):
        a = _file_transfer(a)
    source, dest = Path(a["source"]), Path(a["destination"])
    if source.resolve() != source or dest.resolve() != dest or dest.is_dir():
        raise ToolFailed(
            "Error: the file transfer destination changed or is already a folder.",
            kind="VERIFICATION_FAILED",
        )
    return source, dest


def _copy_file(a: dict[str, Any]) -> str:
    source, dest = _transfer_paths(a)
    if source.is_dir():
        raise ToolFailed("Error: copy_file copies files, not folders.", kind="INVALID_ARGS")
    if changes.no_overwrite():
        if not plain_local_path(source) or not plain_local_path(dest):
            raise ToolFailed("Error: the copy paths changed.", kind="VERIFICATION_FAILED")
        with source.open("rb") as input_file:
            changes.verify_source(source, a.get("_source_version"))
            if not os.path.samestat(source.stat(), os.fstat(input_file.fileno())):
                raise ToolFailed(
                    "The source was replaced while opening it.", kind="VERIFICATION_FAILED"
                )
            output_file = dest.open("xb")
            try:
                with output_file:
                    shutil.copyfileobj(input_file, output_file)
                shutil.copystat(source, dest)
            finally:
                changes.created(dest)
        return f"Copied to {dest}."
    with changes.writing(dest):
        shutil.copy2(source, dest)
    return f"Copied to {dest}."


def _move_file(a: dict[str, Any]) -> str:
    source, dest = _transfer_paths(a)
    if changes.no_overwrite():
        changes.move_new_file(source, dest, a.get("_source_version"))
    else:
        with changes.writing(dest, moved_from=source):
            shutil.move(source, dest)
    return f"Moved to {dest}."


def _delete_file(a: dict[str, Any]) -> str:
    path = absolute_path(a["path"])
    if path.is_dir():
        raise ToolFailed(
            "Error: delete_file deletes single files only, not folders.", kind="INVALID_ARGS"
        )
    if not path.is_file():
        raise ToolFailed(f"Error: file not found: {path}", kind="NOT_FOUND", target=path.name)
    if changes.remove(path):
        return f"Moved {path} to the Recycle Bin."
    return f"Deleted {path} for good: its drive has no Recycle Bin."


def _file_info(a: dict[str, Any]) -> str:
    path = absolute_path(str(a["path"]))
    if not path.exists():
        raise ToolFailed(f"Error: {path} does not exist.", kind="NOT_FOUND", target=path.name)
    st = path.stat()

    def when(t: float) -> str:
        return datetime.fromtimestamp(t).astimezone().strftime("%Y-%m-%d %H:%M")

    lines = [f"Path: {path}", f"Modified: {when(st.st_mtime)}", f"Created: {when(st.st_ctime)}"]
    if path.is_dir():
        items = list(path.iterdir())
        files = sum(1 for i in items if i.is_file())
        lines.insert(1, f"Folder with {files} files and {len(items) - files} folders")
    else:
        size = st.st_size
        human = f"{size / 1024**2:.1f} MB" if size >= 1024**2 else f"{size / 1024:.1f} KB"
        lines.insert(1, f"File, {human} ({size} bytes), type {path.suffix or 'none'}")
    return "\n".join(lines)


def file_tools(search_roots: Callable[[], list[str]]) -> list[Tool]:
    """The file tools; ``search_roots`` gives the folders ``search_files`` looks in."""
    path = text_param("Absolute path.")
    return [
        tool(
            "list_files",
            "List the files and folders in one folder.",
            object_schema(["path"], path=path),
            risk="read_only",
            run=_list_files,
            side_effects=("filesystem",),
            companion_state="file_management",
            reads=arg_paths("path"),
        ),
        tool(
            "read_file",
            "Read the text of a file: plain text, code, Word (.docx), PowerPoint (.pptx), "
            "Excel (.xlsx) or OpenDocument. Long files come in parts; use start to read on.",
            object_schema(
                ["path"],
                path=path,
                start={"type": "integer", "minimum": 0, "description": "Character to start at."},
            ),
            risk="read_only",
            run=_read_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            reads=arg_paths("path"),
            reads_text=True,
        ),
        tool(
            "file_info",
            "Size, type and dates of a file, or what a folder holds.",
            object_schema(["path"], path=path),
            risk="read_only",
            run=_file_info,
            side_effects=("filesystem",),
            companion_state="file_management",
            reads=arg_paths("path"),
        ),
        tool(
            "search_files",
            "Find files by name in the user's allowed folders, or in one folder.",
            object_schema(
                ["query"],
                query=text_param("Words in the file name."),
                folder=text_param("Optional folder to search in."),
            ),
            risk="read_only",
            run=_search_files(search_roots),
            side_effects=("filesystem",),
            companion_state="searching",
            # No folder, or an empty one, searches the allowed folders.
            reads=lambda a: [str(a["folder"])] if a.get("folder") else [],
        ),
        tool(
            "write_file",
            "Create or overwrite a text file. The folder must exist. If the user gave no name "
            "for a new file, choose a clear one and tell them its full path.",
            object_schema(["path", "content"], path=path, content=text_param("The full text.")),
            risk="reversible",
            run=_write_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("path"),
            creates=arg_paths("path"),
            risk_for=riskier_if_exists("destructive", "path"),
            undoable=changes.recyclable("path"),
            records_changes=True,
        ),
        tool(
            "append_to_file",
            "Add text to the end of an existing text file.",
            object_schema(["path", "text"], path=path, text=text_param("Text to add.")),
            risk="reversible",
            run=_append_to_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("path"),
            records_changes=True,
        ),
        tool(
            "create_folder",
            "Create a folder (and missing parent folders).",
            object_schema(["path"], path=path),
            risk="reversible",
            run=_create_folder,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("path"),
            creates=arg_paths("path"),
            records_changes=True,
        ),
        tool(
            "copy_file",
            "Copy a file into a folder or to a new path; the original stays.",
            object_schema(
                ["source", "destination"], source=path, destination=text_param("Folder or path.")
            ),
            risk="reversible",
            run=_copy_file,
            prepare=_file_transfer,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("destination"),
            reads=arg_paths("source"),
            risk_for=riskier_if_exists("destructive", "destination"),
            undoable=changes.recyclable("destination"),
            records_changes=True,
        ),
        tool(
            "move_file",
            "Move or rename a file or folder.",
            object_schema(
                ["source", "destination"], source=path, destination=text_param("Folder or path.")
            ),
            risk="reversible",
            run=_move_file,
            prepare=_file_transfer,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("source", "destination"),
            reads=arg_paths("source"),  # the file arrives where later steps may read it
            risk_for=riskier_if_exists("destructive", "destination"),
            undoable=changes.recyclable("destination"),
            records_changes=True,
        ),
        tool(
            "delete_file",
            "Delete one file. It goes to the Recycle Bin where its drive has one.",
            object_schema(["path"], path=path),
            risk="destructive",
            run=_delete_file,
            side_effects=("filesystem",),
            companion_state="file_management",
            writes=arg_paths("path"),
            undoable=changes.recyclable("path"),
            records_changes=True,
        ),
    ]
