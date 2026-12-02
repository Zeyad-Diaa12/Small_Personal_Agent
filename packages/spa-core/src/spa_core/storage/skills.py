"""The user's skills: folders with a ``SKILL.md`` in SPA's data folder (ADR-0032).

A skill is the Agent Skills format that Claude and Codex use too: ``SKILL.md`` starts with
front matter holding ``name`` and ``description``, then the instructions; the folder may hold
reference files and scripts. Only the user adds, edits, imports or deletes skills, from
Settings; no tool can. Reading a skill's files goes through ``read_file``, which never leaves
the skill's folder.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_SKILL_MD = 200_000  # characters of SKILL.md the editor may save
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_FILES = 300
FILE_CHUNK = 8000  # characters read_file returns at once
META = ".spa.json"  # SPA's own note about the skill: where it came from
SCRIPT_TYPES = (".py", ".ps1", ".js")
TEMPLATE = """---
name: {name}
description: {description}
---

{body}
"""


class SkillError(ValueError):
    """A skill could not be saved, imported or read; the message is for the user."""


@dataclass
class Skill:
    name: str
    description: str
    body: str  # the instructions, after the front matter
    text: str  # the whole SKILL.md
    source: str = "yours"  # or "imported"
    files: list[str] = field(default_factory=list)  # other files, relative, "/" separated
    size: int = 0

    @property
    def scripts(self) -> list[str]:
        return [f for f in self.files if f.lower().endswith(SCRIPT_TYPES)]

    def describe(self) -> dict[str, object]:
        return {
            "name": self.name, "description": self.description, "source": self.source,
            "files": self.files, "scripts": self.scripts, "size": self.size,
            "body_chars": len(self.body),
        }  # fmt: skip


def parse(text: str) -> tuple[dict[str, str], str]:
    """The front matter's simple keys and the body. Understands ``key: value`` (quoted or not)
    and the ``>`` / ``|`` blocks often used for long descriptions; other keys are kept as
    text and ignored. No YAML library (ADR-0032)."""
    text = text.lstrip("﻿")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() in ("---", "..."))
    except StopIteration:
        return {}, text
    meta: dict[str, str] = {}
    i = 1
    while i < end:
        line = lines[i]
        m = re.match(r"([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        i += 1
        if not m or line[:1].isspace():
            continue
        key, value = m.group(1), m.group(2).strip()
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            block: list[str] = []
            while i < end and (not lines[i].strip() or lines[i][:1].isspace()):
                block.append(lines[i].strip())
                i += 1
            literal = value.startswith("|")
            value = ("\n".join(block) if literal else " ".join(b for b in block if b)).strip()
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key] = value
    return meta, "\n".join(lines[end + 1 :]).strip("\n")


def check(meta: dict[str, str]) -> tuple[str, str]:
    """The skill's name and description, or why they can't be used."""
    name, description = meta.get("name", "").strip(), meta.get("description", "").strip()
    if not name:
        raise SkillError("SKILL.md needs a name in its front matter")
    if len(name) > MAX_NAME or not NAME.fullmatch(name):
        raise SkillError(
            f"'{name[:70]}' is not a valid skill name: use lower-case letters, digits and "
            "hyphens, at most 64 characters"
        )
    if not description:
        raise SkillError("SKILL.md needs a description: the model reads it to pick the skill")
    if len(description) > MAX_DESCRIPTION:
        raise SkillError("the description is longer than 1024 characters")
    return name, description


def new_skill_text(name: str, description: str, body: str) -> str:
    one_line = " ".join(description.split())
    quoted = json.dumps(one_line, ensure_ascii=False) if ":" in one_line else one_line
    return TEMPLATE.format(name=name, description=quoted, body=body.strip())


class SkillStore:
    """Skills in ``folder``, one sub-folder each, named after the skill."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    # ---- reading ------------------------------------------------------------------------------
    def list(self) -> list[Skill]:
        out: list[Skill] = []
        if not self.folder.is_dir():
            return out
        for d in sorted(self.folder.iterdir()):
            if d.is_dir() and not _is_link(d):
                skill = self._load(d)
                if skill is not None:
                    out.append(skill)
        return out

    def get(self, name: str) -> Skill | None:
        if not NAME.fullmatch(name or ""):
            return None
        d = self.folder / name
        return self._load(d) if d.is_dir() and not _is_link(d) else None

    def folder_of(self, name: str) -> Path:
        skill = self.get(name)
        if skill is None:
            raise SkillError(f"there is no skill named '{name[:70]}'")
        return self.folder / skill.name

    def read_file(self, name: str, rel: str, offset: int = 0) -> tuple[str, int, int]:
        """Part of one of the skill's files: (text, offset of the next part or -1, total)."""
        path = self.resolve(name, rel)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise SkillError(f"could not read {rel}: {exc.strerror or exc}") from exc
        offset = max(0, offset)
        part = text[offset : offset + FILE_CHUNK]
        nxt = offset + FILE_CHUNK if offset + FILE_CHUNK < len(text) else -1
        return part, nxt, len(text)

    def resolve(self, name: str, rel: str) -> Path:
        """A file inside the skill's folder: no "..", no absolute path, no link anywhere."""
        root = self.folder_of(name)
        parts = PurePosixPath(rel.replace("\\", "/"))
        if not rel or parts.is_absolute() or ":" in rel or ".." in parts.parts:
            raise SkillError("give a path inside the skill, such as reference/notes.md")
        path = root
        for part in parts.parts:
            path = path / part
            if _is_link(path):
                raise SkillError("links inside skills are not followed")
        if not path.is_file() or path.name == META:
            raise SkillError(f"the skill '{name}' has no file {rel}")
        if not path.resolve().is_relative_to(root.resolve()):
            raise SkillError("that path leaves the skill's folder")
        return path

    # ---- changes (the user only) --------------------------------------------------------------
    def save(self, text: str, old_name: str | None = None) -> Skill:
        """Creates or edits a skill from the whole SKILL.md text."""
        if len(text) > MAX_SKILL_MD:
            raise SkillError("SKILL.md is too long (at most 200,000 characters)")
        name, _ = check(parse(text)[0])
        target = self.folder / name
        if old_name and old_name != name:
            source = self.folder_of(old_name)
            if target.exists():
                raise SkillError(f"a skill named '{name}' already exists")
            source.rename(target)
        elif not old_name and target.exists():
            raise SkillError(f"a skill named '{name}' already exists")
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
        return self._loaded(target)

    def delete(self, name: str) -> None:
        shutil.rmtree(self.folder_of(name))

    def import_path(self, source: Path) -> Skill:
        """Copies a skill in from a folder, a ``.zip`` or a ``.skill`` file on this computer."""
        if not source.exists():
            raise SkillError(f"{source} does not exist")
        staging = self.folder / ".importing"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        try:
            if source.is_dir():
                _copy_folder(_skill_root(source), staging)
            elif zipfile.is_zipfile(source):
                _extract_zip(source, staging)
            else:
                raise SkillError("import a folder with a SKILL.md, or a .zip or .skill file")
            root = _skill_root(staging)
            text = (root / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            name, _ = check(parse(text)[0])
            target = self.folder / name
            if target.exists():
                raise SkillError(f"a skill named '{name}' already exists; delete it first")
            (root / META).write_text(json.dumps({"source": "imported"}), encoding="utf-8")
            root.rename(target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return self._loaded(target)

    # ---- helpers ------------------------------------------------------------------------------
    def _loaded(self, d: Path) -> Skill:
        skill = self._load(d)
        if skill is None:
            raise SkillError("the skill was saved but can't be read back; check its SKILL.md")
        return skill

    def _load(self, d: Path) -> Skill | None:
        md = d / "SKILL.md"
        if not md.is_file() or _is_link(md):
            return None
        text = md.read_text(encoding="utf-8", errors="replace")
        meta, body = parse(text)
        try:
            name, description = check(meta)
        except SkillError:
            return None
        if name != d.name:
            return None
        source = "yours"
        with contextlib.suppress(OSError, ValueError, AttributeError):
            source = str(json.loads((d / META).read_text(encoding="utf-8")).get("source", "yours"))
        files, size = [], 0
        for path in _walk(d):
            rel = path.relative_to(d).as_posix()
            size += path.stat().st_size
            if rel not in ("SKILL.md", META):
                files.append(rel)
        return Skill(name, description, body, text, source, sorted(files), size)


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _walk(root: Path) -> list[Path]:
    """Files under ``root``, never following links or junctions."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        dirnames[:] = [n for n in dirnames if not _is_link(here / n)]
        out += [here / n for n in filenames if not _is_link(here / n)]
    return out


def _skill_root(folder: Path) -> Path:
    """The folder holding SKILL.md: this one, or its only sub-folder."""
    if (folder / "SKILL.md").is_file():
        return folder
    subs = [d for d in folder.iterdir() if d.is_dir() and not _is_link(d)]
    if len(subs) == 1 and (subs[0] / "SKILL.md").is_file():
        return subs[0]
    raise SkillError("no SKILL.md found at the top of what you imported")


def _copy_folder(source: Path, target: Path) -> None:
    files = _walk(source)
    if len(files) > MAX_IMPORT_FILES:
        raise SkillError(f"a skill may hold at most {MAX_IMPORT_FILES} files")
    if sum(f.stat().st_size for f in files) > MAX_IMPORT_BYTES:
        raise SkillError("a skill may be at most 5 MB")
    for f in files:
        dest = target / f.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dest)


def _extract_zip(source: Path, target: Path) -> None:
    with zipfile.ZipFile(source) as z:
        members = [i for i in z.infolist() if not i.is_dir()]
        if len(members) > MAX_IMPORT_FILES:
            raise SkillError(f"a skill may hold at most {MAX_IMPORT_FILES} files")
        if sum(i.file_size for i in members) > MAX_IMPORT_BYTES:
            raise SkillError("a skill may be at most 5 MB")
        total = 0
        for info in members:
            if stat.S_ISLNK(info.external_attr >> 16):
                continue  # links are skipped
            parts = PurePosixPath(info.filename.replace("\\", "/"))
            if parts.is_absolute() or ".." in parts.parts or ":" in info.filename:
                raise SkillError(f"the archive has an unsafe path: {info.filename[:80]}")
            dest = target.joinpath(*parts.parts)
            if not dest.resolve().is_relative_to(target.resolve()):
                raise SkillError(f"the archive has an unsafe path: {info.filename[:80]}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, dest.open("wb") as out:
                while chunk := src.read(65536):
                    total += len(chunk)
                    if total > MAX_IMPORT_BYTES:
                        raise SkillError("a skill may be at most 5 MB")
                    out.write(chunk)
