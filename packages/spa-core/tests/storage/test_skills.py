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


def _skill_md(extra: str, name: str = "notes") -> str:
    return f"---\nname: {name}\ndescription: Write notes.\n{extra}---\nbody\n"


@pytest.mark.parametrize(
    "block",
    [
        "metadata:\n  triggers:\n    - write the minutes\n    - 'note this: now'\n",
        "metadata:\n  triggers:\n  - write the minutes\n  - 'note this: now'\n",
        "metadata:\n  triggers: [write the minutes, 'note this: now']\n",
        "metadata:\n  triggers: write the minutes, 'note this: now'\n",
        "metadata:\n  author: Alex Doe\n  triggers:\n\n    - write the minutes\n"
        '    - "note this: now"\n  version: 1\n',
    ],
)
def test_triggers_are_read_from_the_metadata_block(tmp_path: Path, block: str) -> None:
    skill = SkillStore(tmp_path).save(_skill_md(block))
    assert skill.triggers == ["write the minutes", "note this: now"]


@pytest.mark.parametrize(
    ("block", "tools"),
    [
        ("allowed-tools: Read Write\n", ["Read", "Write"]),
        ("allowed-tools: Read, Write\n", ["Read", "Write"]),
        ('allowed-tools: [Read, "Write"]\n', ["Read", "Write"]),
        ("allowed-tools:\n  - Read\n  - Write\n", ["Read", "Write"]),
        ("allowed-tools:\n- Read\n- Write\n", ["Read", "Write"]),
        ("allowed-tools: Bash(git add:*), Read\n", ["Bash", "Read"]),
        ("allowed-tools:\n  - Bash(git:*)\n  - read_file\n", ["Bash", "read_file"]),
        ("allowed-tools: >\n  Read\n  Write\n", ["Read", "Write"]),
        ("allowed-tools: Read, Read\n", ["Read"]),
    ],
)
def test_allowed_tools_in_every_way_agents_write_them(
    tmp_path: Path, block: str, tools: list[str]
) -> None:
    assert SkillStore(tmp_path).save(_skill_md(block)).allowed_tools == tools


def test_compatibility_is_read_and_nothing_odd_stops_a_skill(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    skill = store.save(_skill_md("compatibility: Needs git.\n"))
    assert skill.compatibility == "Needs git."
    for i, odd in enumerate(
        (
            "metadata: {triggers: [a]}\n",
            "metadata:\n  triggers:\n    nested:\n      - a\n",
            "metadata:\n\ttriggers:\n",
            "metadata: 7\n",
            "allowed-tools:\n",
            "allowed-tools: []\n",
            "triggers:\n  - a\n",  # only metadata's triggers count
            "compatibility:\n  - a\n",
        )
    ):
        other = store.save(_skill_md(odd, f"odd-{i}"))
        assert (other.triggers, other.allowed_tools, other.compatibility) == ([], [], "")


def test_triggers_are_limited(tmp_path: Path) -> None:
    lines = "".join(f"    - trigger number {i}\n" for i in range(40)) + f"    - {'x' * 300}\n"
    skill = SkillStore(tmp_path).save(_skill_md("metadata:\n  triggers:\n" + lines))
    assert len(skill.triggers) == sk.MAX_TRIGGERS == 30
    long = SkillStore(tmp_path).save(
        _skill_md(f"metadata:\n  triggers:\n    - {'x' * 300}\n", "long")
    )
    assert long.triggers == ["x" * sk.MAX_TRIGGER_CHARS]


def test_a_skill_without_the_new_fields_loads_as_before(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    store.save(PDF)
    skill = store.get("pdf-forms")
    assert skill is not None
    assert (skill.triggers, skill.compatibility, skill.allowed_tools) == ([], "", [])
    assert skill.description == "Fill in PDF forms. Use when the user has a form to complete."


def test_the_digest_covers_every_file_but_spas_own_note(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    store.save(_skill_md(""))
    folder = store.folder_of("notes")
    (folder / "reference").mkdir()
    (folder / "reference" / "a.md").write_text("one", encoding="utf-8")

    def digest() -> str:
        skill = store.get("notes")
        assert skill is not None and len(skill.digest) == 64
        return skill.digest

    first = digest()
    assert digest() == first
    (folder / sk.META).write_text('{"source": "imported"}', encoding="utf-8")
    assert digest() == first
    (folder / "reference" / "a.md").write_text("two", encoding="utf-8")
    changed = digest()
    assert changed != first
    (folder / "reference" / "a.md").rename(folder / "reference" / "b.md")
    renamed = digest()
    assert renamed not in (first, changed)
    (folder / "extra.py").write_text("", encoding="utf-8")
    assert digest() != renamed
    (folder / "extra.py").unlink()
    (folder / "SKILL.md").write_text(_skill_md("license: none\n"), encoding="utf-8")
    assert digest() not in (renamed,)
    # A note of SPA's own deeper down is a file like any other.
    before = digest()
    (folder / "reference" / sk.META).write_text("{}", encoding="utf-8")
    assert digest() != before


def test_crlf_files_read_as_before(tmp_path: Path) -> None:
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "SKILL.md").write_bytes(
        _skill_md("").replace("\n", "\r\n").encode("utf-8")
    )
    skill = SkillStore(tmp_path).get("notes")
    assert skill is not None and "\r" not in skill.text and skill.text.find(skill.body) > 0


@pytest.mark.parametrize(
    "note", ['{"source": "yours"}', '{"source": "yours", "trusted": "x"}', "not json", "[]", ""]
)
def test_any_note_of_spas_own_means_the_skill_was_imported(tmp_path: Path, note: str) -> None:
    store = SkillStore(tmp_path)
    store.save(_skill_md(""))
    (store.folder_of("notes") / sk.META).write_text(note, encoding="utf-8")
    skill = store.get("notes")
    assert skill is not None and skill.source == "imported"


def test_trust_is_for_the_exact_files(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    skill = store.save(_skill_md(""))
    assert sk.trusted(skill, {})  # the user's own skill
    assert not sk.trusted(skill, {"notes": ""})  # SPA noted it as imported
    assert not sk.trusted(skill, {"notes": "0" * 64})
    assert sk.trusted(skill, {"notes": skill.digest})
    (store.folder_of("notes") / sk.META).write_text("{}", encoding="utf-8")
    imported = store.get("notes")
    assert imported is not None and not sk.trusted(imported, {})
    assert sk.trusted(imported, {"notes": imported.digest})
    # A file that can't be read gives no digest, and no digest is ever trusted.
    assert not sk.trusted(sk.Skill("x", "d", "b", "t", "imported", digest=""), {"x": ""})
