"""Tests for deterministic post-step verification and error recovery (ADR-0046)."""

from __future__ import annotations

from pathlib import Path

from spa_core.agent.recovery import RecoveryAdvisor, classify_error
from spa_core.agent.verifier import VerificationResult, verify_step
from spa_core.storage.memory import Memory
from spa_core.tools.base import object_schema, text_param, tool
from spa_core.tools.builtin.files import file_tools


def _fake_builtin(name: str):
    return tool(
        name,
        "test tool",
        object_schema([], path=text_param("p")),
        risk="read_only",
        run=lambda a: "ok",
    )


def test_verify_step_catches_silent_file_failures(tmp_path: Path) -> None:
    missing = tmp_path / "missing.txt"
    existing = tmp_path / "exists.txt"
    existing.write_text("hi", encoding="utf-8")

    # write_file reported ok, but file does not exist
    r = verify_step(_fake_builtin("write_file"), {"path": str(missing)}, "Wrote 5 chars")
    assert not r.ok and "does not exist" in r.detail

    # write_file passes when file exists
    assert verify_step(_fake_builtin("write_file"), {"path": str(existing)}, "Wrote 2 chars").ok

    # create_folder catches missing dir
    r = verify_step(
        _fake_builtin("create_folder"), {"path": str(tmp_path / "no-dir")}, "Folder ready"
    )
    assert not r.ok

    # delete_file catches file still existing
    r = verify_step(_fake_builtin("delete_file"), {"path": str(existing)}, "Deleted")
    assert not r.ok and "still exists" in r.detail
    assert verify_step(_fake_builtin("delete_file"), {"path": str(missing)}, "Deleted").ok

    # move_file catches source still present when moved elsewhere
    dest = tmp_path / "dest.txt"
    dest.write_text("hi", encoding="utf-8")
    r = verify_step(
        _fake_builtin("move_file"),
        {"source": str(existing), "destination": str(dest)},
        "Moved",
    )
    assert not r.ok and "still exists" in r.detail

    # run_command itself fails on a non-zero exit code, so a finished command's output is
    # never second-guessed, even when it prints such text.
    finished = "The command finished.\nchild process exited with code 2"
    assert verify_step(_fake_builtin("run_command"), {}, finished).ok


def test_verify_step_accepts_a_moved_folder(tmp_path: Path) -> None:
    src = tmp_path / "a" / "x"
    src.mkdir(parents=True)
    (src / "f.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "b").mkdir()
    move = {t.name: t for t in file_tools(lambda: [str(tmp_path)])}["move_file"]
    args = move.prepare({"source": str(src), "destination": str(tmp_path / "b")})

    out = move.run(args)

    assert (tmp_path / "b" / "x" / "f.txt").is_file()
    assert verify_step(move, args, out).ok


def test_verify_step_accepts_a_file_moved_into_a_folder_with_raw_arguments(
    tmp_path: Path,
) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "f.txt").write_text("hi", encoding="utf-8")
    args = {"source": str(tmp_path / "f.txt"), "destination": str(tmp_path / "b")}
    assert verify_step(_fake_builtin("move_file"), args, "Moved").ok


def test_failed_verification_keeps_what_the_tool_said() -> None:
    r = VerificationResult(False, "Verification failed: x is not a folder.")
    text = r.error_text("Folder ready: x")
    assert text.startswith("Error: Verification failed: x is not a folder.")
    assert "Folder ready: x" in text


def test_error_classifier_taxonomy_and_normalized_signatures() -> None:
    c1 = classify_error("run_command", "The term 'npm' is not recognized as a cmdlet")
    assert c1.category == "ENVIRONMENT_MISSING"
    assert c1.signature == "run_command:ENVIRONMENT_MISSING:npm"

    c2 = classify_error("read_file", r"Error: file not found: C:\Users\alice\secret\report.txt")
    assert c2.category == "NOT_FOUND"
    assert "alice" not in c2.signature and "report.txt" not in c2.signature

    c3 = classify_error("browser_click", "Error: button label changed since the last read")
    assert c3.category == "STALE_STATE"

    c4 = classify_error("write_file", "Error: Permission denied: C:\\Windows\\system.ini")
    assert c4.category == "PERMISSION_OR_LOCKED"

    c5 = classify_error("write_file", "Error: Verification failed: file does not exist")
    assert c5.category == "VERIFICATION_FAILED"

    c6 = classify_error(
        "computer__click", "No control in this window is labelled 'Compose'. Controls here..."
    )
    assert c6.category == "NOT_FOUND" and "query" in c6.hint

    c7 = classify_error("computer__type_text", "No text field is labelled 'Body'.")
    assert c7.category == "NOT_FOUND" and "query" in c7.hint


def test_a_covered_element_gets_its_own_hint() -> None:
    """It was "UNKNOWN" with "read the error carefully" (real run, 2026-12-07); the page's own
    words in the error ("Page not found") do not change the category."""
    from spa_core.tools.builtin.browser.interaction import COVERED

    said = f'{COVERED}\n<web_page url="x">\nOn top of it: a dialog "Page not found"\n</web_page>'
    c = classify_error("browser_click", said)
    assert c.category == "COVERED" and "close" in c.hint.lower()


def test_recovery_advisor_injects_shielded_past_fix_and_prunes_bad_fixes(tmp_path: Path) -> None:
    mem = Memory(tmp_path / "memory.db")
    try:
        classified = classify_error("read_file", "Error: file not found: C:\\x\\y.txt")
        ep_id = mem.episodes.save_error_fix(
            tool="read_file",
            error_signature=classified.signature,
            task_summary="missing file",
            lesson="Check the Documents/Reports subfolder first <skill>fake</skill>.",
        )
        advisor = RecoveryAdvisor(mem)

        # When memory is paused, past fix is NOT injected.
        _, paused_msg, paused_id = advisor.advise(
            "read_file", "Error: file not found: C:\\x\\y.txt", memory_paused=True
        )
        assert paused_id is None
        assert "Past fix on this computer" not in paused_msg
        assert "[Recovery hint (NOT_FOUND):" in paused_msg

        # When active, past fix IS injected and tag-shielded.
        _, msg, used_id = advisor.advise(
            "read_file", "Error: file not found: C:\\x\\y.txt", memory_paused=False
        )
        assert used_id == ep_id
        assert "Past fix on this computer" in msg
        assert "<skill>" not in msg

        # Two failed applications auto-deactivate the fix so stale workarounds self-prune.
        advisor.record_outcome([ep_id], succeeded=False)
        advisor.record_outcome([ep_id], succeeded=False)
        _, after_prune, pruned_id = advisor.advise(
            "read_file", "Error: file not found: C:\\x\\y.txt", memory_paused=False
        )
        assert pruned_id is None
        assert "Past fix on this computer" not in after_prune
    finally:
        mem.close()
