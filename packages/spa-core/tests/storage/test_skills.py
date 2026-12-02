"""The skill store (ADR-0032): format, names, import limits, and reads that stay inside."""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pytest
from spa_core.storage import skills as sk
from spa_core.storage.skills import SkillError, SkillStore, new_skill_text, parse

PDF = """---
name: pdf-forms
description: >
  Fill in PDF forms.
  Use when the user has a form to complete.
license: Apache-2.0
---

# Filling forms

Read reference/fields.md first.
"""


def test_front_matter_is_read_without_yaml() -> None:
    meta, body = parse(PDF)
    assert meta["name"] == "pdf-forms"
    assert meta["description"] == "Fill in PDF forms. Use when the user has a form to complete."
    assert meta["license"] == "Apache-2.0"
    assert body.startswith("# Filling forms")
    meta, _ = parse("---\nname: \"x\"\ndescription: 'a: b'\n---\nbody")
    assert meta == {"name": "x", "description": "a: b"}
    meta, _ = parse("---\nname: x\ndescription: |\n  line one\n  line two\n---\n")
    assert meta["description"] == "line one\nline two"
    assert parse("no front matter") == ({}, "no front matter")


def test_names_follow_the_agent_skills_rules(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    for bad in ("PDF", "pdf_forms", "-pdf", "a" * 65, "../x"):
        with pytest.raises(SkillError):
            store.save(new_skill_text(bad, "d", "b"))
    with pytest.raises(SkillError, match="description"):
        store.save("---\nname: ok\n---\nbody")


def test_save_edit_rename_and_delete(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    store.save(new_skill_text("notes", "Write notes: short and clear.", "Use bullets."))
    with pytest.raises(SkillError, match="already exists"):
        store.save(new_skill_text("notes", "again", "x"))
    skill = store.get("notes")
    assert skill is not None and skill.source == "yours" and skill.body == "Use bullets."
    assert skill.description == "Write notes: short and clear."
    store.save(new_skill_text("meeting-notes", "Notes.", "Use bullets."), old_name="notes")
    assert store.get("notes") is None and store.get("meeting-notes") is not None
    store.delete("meeting-notes")
    assert store.list() == []


def _folder(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "pdf-forms"
    (src / "reference").mkdir(parents=True)
    (src / "scripts").mkdir()
    (src / "SKILL.md").write_text(PDF, encoding="utf-8")
    (src / "reference" / "fields.md").write_text("x" * 20_000, encoding="utf-8")
    (src / "scripts" / "fill.py").write_text("print('filled')", encoding="utf-8")
    return src


def test_import_a_folder_and_read_its_files_part_by_part(tmp_path: Path) -> None:
    store = SkillStore(tmp_path / "skills")
    skill = store.import_path(_folder(tmp_path).parent)  # its only sub-folder holds SKILL.md
    assert skill.source == "imported" and skill.scripts == ["scripts/fill.py"]
    assert skill.files == ["reference/fields.md", "scripts/fill.py"]
    text, nxt, total = store.read_file("pdf-forms", "reference/fields.md")
    assert len(text) == sk.FILE_CHUNK and nxt == sk.FILE_CHUNK and total == 20_000
    with pytest.raises(SkillError, match="already exists"):
        store.import_path(_folder(tmp_path / "again"))


def test_reads_never_leave_the_skill(tmp_path: Path) -> None:
    store = SkillStore(tmp_path / "skills")
    store.import_path(_folder(tmp_path))
    (tmp_path / "skills" / "secret.txt").write_text("no", encoding="utf-8")
    for rel in ("../secret.txt", "..\\secret.txt", "/etc/passwd", "C:/Windows/win.ini",
                "reference/../../secret.txt", ".spa.json", ""):  # fmt: skip
        with pytest.raises(SkillError):
            store.read_file("pdf-forms", rel)
    with pytest.raises(SkillError):
        store.read_file("../skills", "SKILL.md")


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows only")
def test_links_inside_a_skill_are_not_followed(tmp_path: Path) -> None:
    import subprocess

    store = SkillStore(tmp_path / "skills")
    store.import_path(_folder(tmp_path))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("private", encoding="utf-8")
    link = tmp_path / "skills" / "pdf-forms" / "linked"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],  # noqa: S603, S607
                   check=True, capture_output=True)  # fmt: skip
    with pytest.raises(SkillError):
        store.read_file("pdf-forms", "linked/private.txt")
    skill = store.get("pdf-forms")
    assert skill is not None and not any(f.startswith("linked") for f in skill.files)


def _zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in entries.items():
            z.writestr(name, text)
    return buf.getvalue()


def test_import_a_zip_safely(tmp_path: Path) -> None:
    store = SkillStore(tmp_path / "skills")
    good = tmp_path / "pdf.skill"
    good.write_bytes(_zip({"pdf-forms/SKILL.md": PDF, "pdf-forms/reference/a.md": "a"}))
    assert store.import_path(good).files == ["reference/a.md"]
    evil = tmp_path / "evil.zip"
    evil.write_bytes(_zip({"SKILL.md": PDF.replace("pdf-forms", "evil"), "../../escape.txt": "x"}))
    with pytest.raises(SkillError, match="unsafe path"):
        store.import_path(evil)
    assert not (tmp_path / "escape.txt").exists() and store.get("evil") is None
    big = tmp_path / "big.zip"
    big.write_bytes(_zip({"SKILL.md": PDF.replace("pdf-forms", "big"),
                          "blob.txt": "x" * (sk.MAX_IMPORT_BYTES + 1)}))  # fmt: skip
    with pytest.raises(SkillError, match="5 MB"):
        store.import_path(big)
    none = tmp_path / "none.zip"
    none.write_bytes(_zip({"readme.md": "x"}))
    with pytest.raises(SkillError, match=r"SKILL\.md"):
        store.import_path(none)
    assert sorted(p.name for p in (tmp_path / "skills").iterdir()) == ["pdf-forms"]
