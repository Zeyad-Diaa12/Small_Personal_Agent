"""Undoing SPA's file changes (ADR-0045). The Recycle Bin is a temporary folder (conftest)."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path
from typing import Any

import pytest
from spa_core.tools.base import ToolFailed
from spa_core.tools.changes import Change, Journal, preview_change, recording, undo, writing


def run(tools: dict[str, Any], name: str, journal: Journal, **args: Any) -> str:
    tool = tools[name]
    with recording(journal):
        return tool.run(tool.prepare(args))


def kinds(journal: Journal) -> list[str]:
    return [c.kind for c in journal.changes]


def test_delete_goes_to_the_recycle_bin_and_undo_restores_it(tools, tmp_path) -> None:
    f = tmp_path / "notes.txt"
    f.write_text("keep me", encoding="utf-8")
    j = Journal()
    result = run(tools, "delete_file", j, path=str(f))
    assert not f.exists()
    assert "Recycle Bin" in result
    assert kinds(j) == ["deleted"]
    outcome = undo(j.changes)
    assert f.read_text(encoding="utf-8") == "keep me"
    assert len(outcome.undone) == 1 and not outcome.skipped


def test_delete_without_a_recycle_bin_is_permanent_and_says_so(tools, tmp_path, recycle_bin):
    recycle_bin.no_bin.append(tmp_path / "usb")
    f = tmp_path / "usb" / "a.txt"
    f.parent.mkdir()
    f.write_text("x", encoding="utf-8")
    j = Journal()
    result = run(tools, "delete_file", j, path=str(f))
    assert not f.exists()
    assert "for good" in result
    assert kinds(j) == ["permanent"] and not j.undoable
    outcome = undo(j.changes)
    assert not outcome.undone and "no Recycle Bin" in outcome.skipped[0][1]


def test_overwrite_keeps_the_old_version_and_undo_brings_it_back(tools, tmp_path) -> None:
    f = tmp_path / "report.txt"
    f.write_text("old", encoding="utf-8")
    j = Journal()
    run(tools, "write_file", j, path=str(f), content="new")
    assert f.read_text(encoding="utf-8") == "new"
    assert kinds(j) == ["overwritten"]
    undo(j.changes)
    assert f.read_text(encoding="utf-8") == "old"


def test_a_new_file_goes_to_the_recycle_bin_on_undo(tools, tmp_path, recycle_bin) -> None:
    f = tmp_path / "new.txt"
    j = Journal()
    run(tools, "write_file", j, path=str(f), content="hello")
    assert kinds(j) == ["created"]
    undo(j.changes)
    assert not f.exists()
    assert any(recycle_bin.folder.glob("$R*"))  # not erased: SPA never deletes for good on undo


def test_move_and_rename_are_undone(tools, tmp_path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("a", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    j = Journal()
    run(tools, "move_file", j, source=str(src), destination=str(tmp_path / "sub"))
    run(
        tools,
        "move_file",
        j,
        source=str(tmp_path / "sub" / "a.txt"),
        destination=str(tmp_path / "sub" / "b.txt"),
    )
    assert kinds(j) == ["moved", "moved"]
    undo(j.changes)
    assert src.read_text(encoding="utf-8") == "a"
    assert not (tmp_path / "sub" / "b.txt").exists()


def test_move_onto_an_existing_file_undoes_both(tools, tmp_path) -> None:
    src, dest = tmp_path / "a.txt", tmp_path / "b.txt"
    src.write_text("a", encoding="utf-8")
    dest.write_text("b", encoding="utf-8")
    j = Journal()
    run(tools, "move_file", j, source=str(src), destination=str(dest))
    assert kinds(j) == ["overwritten", "moved"]
    undo(j.changes)
    assert src.read_text(encoding="utf-8") == "a"
    assert dest.read_text(encoding="utf-8") == "b"


def test_copy_onto_an_existing_file_is_undone(tools, tmp_path) -> None:
    src, dest = tmp_path / "a.txt", tmp_path / "b.txt"
    src.write_text("a", encoding="utf-8")
    dest.write_text("b", encoding="utf-8")
    j = Journal()
    run(tools, "copy_file", j, source=str(src), destination=str(dest))
    undo(j.changes)
    assert dest.read_text(encoding="utf-8") == "b" and src.read_text(encoding="utf-8") == "a"


def test_append_is_undone(tools, tmp_path) -> None:
    f = tmp_path / "log.txt"
    f.write_text("one\n", encoding="utf-8")
    j = Journal()
    run(tools, "append_to_file", j, path=str(f), text="two\n")
    assert f.read_text(encoding="utf-8") == "one\ntwo\n"
    undo(j.changes)
    assert f.read_text(encoding="utf-8") == "one\n"


def test_undo_never_overwrites_a_file_changed_after_spa(tools, tmp_path) -> None:
    """Blocking (ADR-0045 §6): the user's later edit always survives an undo."""
    f = tmp_path / "doc.txt"
    f.write_text("original", encoding="utf-8")
    j = Journal()
    run(tools, "write_file", j, path=str(f), content="by SPA")
    f.write_text("the user's later edit", encoding="utf-8")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    outcome = undo(j.changes)
    assert f.read_text(encoding="utf-8") == "the user's later edit"
    assert not outcome.undone and "changed after" in outcome.skipped[0][1]


def test_undo_skips_a_deleted_file_whose_name_is_taken(tools, tmp_path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("old", encoding="utf-8")
    j = Journal()
    run(tools, "delete_file", j, path=str(f))
    f.write_text("someone else's", encoding="utf-8")
    outcome = undo(j.changes)
    assert f.read_text(encoding="utf-8") == "someone else's"
    assert "has its name" in outcome.skipped[0][1]


def test_new_folders_are_removed_only_when_empty(tools, tmp_path) -> None:
    j = Journal()
    run(tools, "create_folder", j, path=str(tmp_path / "x" / "y"))
    run(tools, "create_folder", j, path=str(tmp_path / "p"))
    (tmp_path / "p" / "user.txt").write_text("mine", encoding="utf-8")
    assert kinds(j) == ["created", "created", "created"]
    outcome = undo(j.changes)
    assert not (tmp_path / "x").exists()
    assert (tmp_path / "p" / "user.txt").exists()
    assert [why for _, why in outcome.skipped] == ["the folder is not empty"]


def test_extracted_files_are_undone(tools, tmp_path) -> None:
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("docs/one.txt", "1")
        z.writestr("two.txt", "2")
    j = Journal()
    run(tools, "unzip", j, archive=str(archive), destination=str(tmp_path / "out"))
    assert (tmp_path / "out" / "docs" / "one.txt").exists()
    undo(j.changes)
    assert not (tmp_path / "out").exists()


def test_a_failed_write_puts_the_old_file_back(tmp_path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("old", encoding="utf-8")
    j = Journal()
    with pytest.raises(OSError), recording(j), writing(f):
        raise OSError("disk full")
    assert f.read_text(encoding="utf-8") == "old"
    assert j.changes == []


def test_without_a_journal_tools_still_recycle(tools, tmp_path, recycle_bin) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    tools["delete_file"].run({"path": str(f)})
    assert any(recycle_bin.folder.glob("$R*"))


def test_the_approval_card_says_whether_a_delete_can_be_undone(tools, check, tmp_path, recycle_bin):
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    d = check(tools["delete_file"], {"path": str(f)}, allowed=[str(tmp_path)])
    assert d.action == "ask" and "Recycle Bin" in d.reason
    recycle_bin.no_bin.append(tmp_path)
    d = check(tools["delete_file"], {"path": str(f)}, allowed=[str(tmp_path)])
    assert d.action == "ask" and "cannot be undone" in d.reason


def test_a_failing_recycle_changes_nothing(tools, tmp_path, recycle_bin) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")

    def refuse(path: Path) -> str:
        from spa_core.integrations.recycle_bin import RecycleFailed

        raise RecycleFailed("Windows did not move it.")

    recycle_bin.recycle = refuse  # type: ignore[method-assign]
    with pytest.raises(ToolFailed):
        tools["write_file"].run({"path": str(f), "content": "new"})
    assert f.read_text(encoding="utf-8") == "x"


def test_overwrite_records_recycled_file_before_writing(tmp_path, recycle_bin) -> None:
    path = tmp_path / "settings.txt"
    path.write_text("previous", encoding="utf-8")
    saved: list[Change] = []
    journal = Journal(saved.append)
    with recording(journal), writing(path):
        assert len(saved) == 1 and saved[0].pending
        assert recycle_bin.holds(saved[0].record)
        assert not path.exists()
        path.write_text("updated", encoding="utf-8")
    assert journal.changes == [saved[1]]
    assert saved[0].journal_id == saved[1].journal_id
    assert not saved[1].pending


def test_interrupted_move_can_be_reversed_from_the_intents(tmp_path: Path) -> None:
    source, dest = tmp_path / "source.txt", tmp_path / "dest.txt"
    source.write_text("source data", encoding="utf-8")
    dest.write_text("destination data", encoding="utf-8")
    saved: list[Change] = []
    with recording(Journal(saved.append)), writing(dest, moved_from=source):
        source.rename(dest)
        interrupted = saved.copy()
        assert len(interrupted) == 2 and all(change.pending for change in interrupted)
    outcome = undo(interrupted)
    assert len(outcome.undone) == 2 and not outcome.skipped
    assert source.read_text(encoding="utf-8") == "source data"
    assert dest.read_text(encoding="utf-8") == "destination data"


def test_undo_rolls_back_current_version_when_restore_fails(
    tools, tmp_path, recycle_bin, monkeypatch
) -> None:
    path = tmp_path / "settings.txt"
    path.write_text("previous", encoding="utf-8")
    journal = Journal()
    run(tools, "write_file", journal, path=str(path), content="updated")
    original = journal.changes[0].record
    restore = recycle_bin.restore

    def fail_once(record: str, dest: Path) -> None:
        if record == original:
            raise PermissionError("temporarily blocked")
        restore(record, dest)

    with monkeypatch.context() as patch:
        patch.setattr(recycle_bin, "restore", fail_once)
        outcome = undo(journal.changes)
        assert "temporarily blocked" in outcome.skipped[0][1]
        assert path.read_text(encoding="utf-8") == "updated"
        assert recycle_bin.holds(original)
    assert len(undo(journal.changes).undone) == 1
    assert path.read_text(encoding="utf-8") == "previous"


def test_preview_is_bounded_and_leaves_files_in_place(tmp_path: Path) -> None:
    path = tmp_path / "report.txt"
    old = "previous\n" * 80
    path.write_text(old, encoding="utf-8")
    args = {"path": str(path), "content": "new\n" * 80}
    preview = preview_change("write_file", args, [tmp_path])
    assert preview is not None and preview["kind"] == "overwritten"
    assert len(preview["diff_lines"]) == 20 and "-previous" in preview["diff_lines"]
    assert preview == preview_change("write_file", args, [tmp_path])
    assert preview_change("write_file", args, [tmp_path / "other"]) is None
    deleted = preview_change("delete_file", {"path": str(path)}, [tmp_path])
    assert deleted is not None and deleted["kind"] == "deleted"
    destination = tmp_path / "archive"
    destination.mkdir()
    moved = preview_change(
        "move_file", {"source": str(path), "destination": str(destination)}, [tmp_path]
    )
    assert moved is not None and str(destination / path.name) in moved["summary"]
    assert path.read_text(encoding="utf-8") == old and not list(destination.iterdir())
