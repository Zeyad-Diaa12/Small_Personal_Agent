"""The user's skills: folders with a ``SKILL.md`` in SPA's data folder (ADR-0032).

A skill is the Agent Skills format that Claude and Codex use too: ``SKILL.md`` starts with
front matter holding ``name`` and ``description``, then the instructions; the folder may hold
reference files and scripts. Only the user adds, edits, imports or deletes skills, from
Settings; no tool can. Reading a skill's files goes through ``read_file``, which never leaves
the skill's folder.

A skill that was imported is someone else's text until the user trusts its exact files
(ADR-0079): ``Skill.digest`` covers them, and the user's trust is kept in SPA's settings, never
in the skill's folder. ``.spa.json`` marks an imported skill; whatever it says, it can only mean
that.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_SKILL_MD = 200_000  # characters of SKILL.md the editor may save
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_FILES = 300
FILE_CHUNK = 8000  # characters read_file returns at once
MAX_TRIGGERS = 30
MAX_TRIGGER_CHARS = 100
MAX_COMPATIBILITY = 500
MAX_ALLOWED_TOOLS = 50
META = ".spa.json"  # SPA's own note about the skill: where it came from
SCRIPT_TYPES = (".py", ".ps1", ".js")
TEMPLATE = """---
name: {name}
description: {description}
---

{body}
"""
_KEY = re.compile(r"([ \t]*)([A-Za-z0-9_-]+)[ \t]*:(?:[ \t]+(.*))?$")
_ITEM = re.compile(r"[ \t]*-[ \t]+(.*)$")
_PART = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^,]*))\s*(?:,|$)""")
_TOOL = re.compile(r"[\w.:*-]{1,80}")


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
    triggers: list[str] = field(default_factory=list)  # phrases that call for it
    compatibility: str = ""
    allowed_tools: list[str] = field(default_factory=list)  # as written; empty means no list
    digest: str = ""  # of every file but SPA's own note; "" when one can't be read

    @property
    def scripts(self) -> list[str]:
        return [f for f in self.files if f.lower().endswith(SCRIPT_TYPES)]

    def describe(self) -> dict[str, object]:
        return {
            "name": self.name, "description": self.description, "source": self.source,
            "files": self.files, "scripts": self.scripts, "size": self.size,
            "body_chars": len(self.body), "triggers": self.triggers,
            "compatibility": self.compatibility, "allowed_tools": self.allowed_tools,
            "digest": self.digest,
        }  # fmt: skip


def imported(skill: Skill, marks: Mapping[str, str]) -> bool:
    """Whether someone else wrote the skill: its folder says so, or SPA noted it when it was
    imported or trusted."""
    return skill.source == "imported" or skill.name in marks


def trusted(skill: Skill, marks: Mapping[str, str]) -> bool:
    """Whether the skill's own words may reach the model as the user's (ADR-0079). ``marks``
    are the digests the user trusted, by name; no digest is ever trusted."""
    if not imported(skill, marks):
        return True
    return bool(skill.digest) and marks.get(skill.name) == skill.digest


def parse(text: str) -> tuple[dict[str, str], str]:
    """The front matter's simple keys and the body. Understands ``key: value`` (quoted or not)
    and the ``>`` / ``|`` blocks often used for long descriptions; other keys are kept as
    text and ignored. No YAML library (ADR-0032)."""
    text = text.lstrip("﻿")
    fenced = _fenced(text)
    if fenced is None:
        return {}, text
    front, rest = fenced
    meta: dict[str, str] = {}
    i = 0
    while i < len(front):
        line = front[i]
        m = re.match(r"([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        i += 1
        if not m or line[:1].isspace():
            continue
        key, value = m.group(1), m.group(2).strip()
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            block: list[str] = []
            while i < len(front) and (not front[i].strip() or front[i][:1].isspace()):
                block.append(front[i].strip())
                i += 1
            literal = value.startswith("|")
            value = ("\n".join(block) if literal else " ".join(b for b in block if b)).strip()
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key] = value
    return meta, "\n".join(rest).strip("\n")


def _fenced(text: str) -> tuple[list[str], list[str]] | None:
    """The lines of the front matter and the lines after it, or None without one."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), 0)
    return (lines[1:end], lines[end + 1 :]) if end else None


# ---- the fields other agents' skills carry (ADR-0079) -----------------------------------------
# Read on their own and only as far as they are plain: anything odd is ignored, so that a skill
# that loads without them still loads with them.


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _under(lines: list[str], at: int, indent: int) -> list[str]:
    """The lines that belong to the key on ``lines[at]``: deeper ones, and list items at its
    own depth, which YAML allows."""
    out: list[str] = []
    for line in lines[at + 1 :]:
        content = line.strip()
        if content and not (
            _indent(line) > indent or (_indent(line) == indent and content.startswith("- "))
        ):
            break
        out.append(line)
    return out


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def _listed(inline: str, under: list[str]) -> list[str]:
    """A list as ``- item`` lines, as ``[a, b]`` or as one comma-separated line."""
    inline = inline.strip()
    if inline:
        if inline.startswith("[") and inline.endswith("]"):
            inline = inline[1:-1]
        found = [next((g for g in m if g), "") for m in _PART.findall(inline)]
    else:
        rows = [line for line in under if line.strip()]
        if not rows or not _ITEM.match(rows[0]):
            return []  # nothing, or a block that is not a list
        depth = _indent(rows[0])
        found = [
            m.group(1)
            for line in rows
            if _indent(line) == depth and (m := _ITEM.match(line)) is not None
        ]
    return [v for v in (_unquote(f) for f in found) if v]


def _triggers(front: list[str]) -> list[str]:
    """``metadata.triggers``, one level down."""
    for at, line in enumerate(front):
        if line.rstrip() != "metadata:":
            continue
        children = _under(front, at, 0)
        depth = next((_indent(c) for c in children if c.strip()), 0)
        for j, child in enumerate(children):
            m = _KEY.match(child)
            if m and len(m.group(1)) == depth and m.group(2) == "triggers":
                found = _listed(m.group(3) or "", _under(children, j, depth))
                cut = [t[:MAX_TRIGGER_CHARS].strip() for t in found]
                return list(dict.fromkeys(cut))[:MAX_TRIGGERS]
        break
    return []


def _allowed_tools(meta: dict[str, str], front: list[str]) -> list[str]:
    """``allowed-tools``, a list or text split by spaces or commas; ``Bash(git:*)`` is
    ``Bash``."""
    text = meta.get("allowed-tools", "")
    if not text:
        at = next((i for i, line in enumerate(front) if line.rstrip() == "allowed-tools:"), -1)
        text = " ".join(_listed("", _under(front, at, 0))) if at >= 0 else ""
    words = re.split(r"[\s,\[\]]+", re.sub(r"\([^)]*\)?", " ", text))
    names = [w for w in (_unquote(word) for word in words) if _TOOL.fullmatch(w)]
    return list(dict.fromkeys(names))[:MAX_ALLOWED_TOOLS]


def _digest(files: list[tuple[str, Path]], skill_md: bytes) -> str:
    """Over the name and contents of every file but SPA's own note, so that any change,
    rename, new file or removed file is seen. ``SKILL.md`` counts as the bytes it was read
    from."""
    out = hashlib.sha256()
    for rel, path in sorted(files):
        if rel == META:
            continue
        try:
            data = skill_md if rel == "SKILL.md" else path.read_bytes()
        except OSError:
            return ""
        for part in (rel.encode("utf-8", "surrogateescape"), data):
            out.update(len(part).to_bytes(8, "big"))
            out.update(part)
    return out.hexdigest()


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
        data = md.read_bytes()
        text = data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
        meta, body = parse(text)
        try:
            name, description = check(meta)
        except SkillError:
            return None
        if name != d.name:
            return None
        # SPA writes the note only at import, so having one is what says "imported".
        source = "imported" if (d / META).exists() or (d / META).is_symlink() else "yours"
        found = [(path.relative_to(d).as_posix(), path) for path in _walk(d)]
        size = sum(path.stat().st_size for _, path in found)
        files = sorted(rel for rel, _ in found if rel not in ("SKILL.md", META))
        fenced = _fenced(text)
        front = fenced[0] if fenced else []
        return Skill(
            name, description, body, text, source, files, size,
            triggers=_triggers(front),
            compatibility=meta.get("compatibility", "")[:MAX_COMPATIBILITY],
            allowed_tools=_allowed_tools(meta, front),
            digest=_digest(found, data),
        )  # fmt: skip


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
