"""Tests for deterministic post-step verification and error recovery (ADR-0046)."""

from __future__ import annotations

import ast
import re
import socket
import urllib.error
from email.message import Message
from pathlib import Path
from typing import get_args

import pytest
import spa_core.tools
from spa_core.agent.recovery import _RULES, RecoveryAdvisor, classify_error, is_outage
from spa_core.agent.verifier import VerificationResult, verify_step
from spa_core.storage.memory import Memory
from spa_core.tools.base import (
    EffectUnknown,
    ErrorKind,
    ToolFailed,
    object_schema,
    text_param,
    tool,
)
from spa_core.tools.builtin.files import file_tools
from spa_core.tools.builtin.net_guard import fetch_problem
from spa_core.tools.builtin.web import CHECKED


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


def _fetch_error(exc: OSError) -> str:
    return fetch_problem("https://example.org/a", exc)


def _status(code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.org/a", code, reason, Message(), None)


@pytest.mark.parametrize(
    "text",
    [
        _fetch_error(TimeoutError("timed out")),
        _fetch_error(_status(429, "Too Many Requests")),
        _fetch_error(_status(500, "Internal Server Error")),
        _fetch_error(_status(503, "Service Unavailable")),
        _fetch_error(urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))),
        _fetch_error(urllib.error.URLError(ConnectionRefusedError(
            10061, "No connection could be made because the target machine actively refused it"
        ))),
        _fetch_error(ConnectionResetError(
            10054, "An existing connection was forcibly closed by the remote host"
        )),
        "Error: cannot resolve example.org",
        "Error: SPA's browser did not answer in time. The action may still finish; read the "
        "page before trying again.",
        "Error: Page.goto: net::ERR_NAME_NOT_RESOLVED at https://example.org/",
        "Read the window, but the app did not answer for 30 seconds.",
        "Its window does not answer right now. Wait a moment, then read it again.",
        "Access is denied.\nfile not found\n[stopped after 120 seconds]",
        "The script was stopped after 120 seconds.",
        CHECKED,
    ],
)  # fmt: skip
def test_timeouts_and_network_failures_are_not_unknown(text: str) -> None:
    assert classify_error("fetch_url", text).category == "EXTERNAL_RATE_OR_BLOCK"


def test_a_command_about_resolving_names_in_code_is_not_a_network_failure() -> None:
    said = "The command failed with exit code 1.\nmain.c: error: cannot resolve symbol 'total'"
    assert classify_error("run_command", said).category != "EXTERNAL_RATE_OR_BLOCK"


def test_a_time_limit_of_spas_own_says_so() -> None:
    hint = classify_error("run_command", "partial output\n[stopped after 120 seconds]").hint
    assert "time limit" in hint and "source" not in hint


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Error: there is no fact 3; use recall to find its id.", "NOT_FOUND"),
        ("Error: there is no tab 4. Use action list.", "NOT_FOUND"),
        ("Error: no skill named 'notes' is turned on. Turned on: none.", "NOT_FOUND"),
        ("Error: no file at C:\\ok\\photo.png.", "NOT_FOUND"),
        (_fetch_error(_status(404, "Not Found")), "NOT_FOUND"),
        (_fetch_error(_status(410, "Gone")), "NOT_FOUND"),
        ("Error: no app called Sample Editor is installed.", "ENVIRONMENT_MISSING"),
        ("Error: install Python to run a Python skill script.", "ENVIRONMENT_MISSING"),
        ("Error: PowerShell is not available on this computer.", "ENVIRONMENT_MISSING"),
        ("Error: SPA never runs commands as administrator.", "PERMISSION_OR_LOCKED"),
        (
            "Error: commands only run inside your allowed folders; C:\\x is not one.",
            "PERMISSION_OR_LOCKED",
        ),
        (
            "Error: example.org points to a local or private address; SPA only reaches public "
            "websites.",
            "PERMISSION_OR_LOCKED",
        ),
        ("Error: example.org connected to a non-public address.", "PERMISSION_OR_LOCKED"),
        ("Error: the command is empty.", "INVALID_ARGS"),
    ],
)
def test_clear_tool_errors_have_a_category(text: str, category: str) -> None:
    assert classify_error("t", text).category == category


def test_a_missing_page_points_back_to_the_web() -> None:
    hint = classify_error("fetch_url", _fetch_error(_status(410, "Gone"))).hint
    assert "page" in hint and "folder" not in hint


def _rendered(node: ast.expr, names: dict[str, str]) -> str:
    """The text an error expression builds, with "1" wherever a value is only known at run time,
    so that no variable's name takes part in the classification."""
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(
            _rendered(v.value if isinstance(v, ast.FormattedValue) else v, names)
            for v in node.values
        )
    if isinstance(node, ast.BinOp):
        return _rendered(node.left, names) + _rendered(node.right, names)
    if isinstance(node, ast.Name):
        return names.get(node.id, "1")
    return "1"


def _tool_error_texts() -> list[str]:
    """Every message the built-in tools raise, read from their source."""
    folder = Path(spa_core.tools.__file__).parent
    trees = [ast.parse(f.read_text(encoding="utf-8")) for f in sorted(folder.rglob("*.py"))]
    names: dict[str, str] = {}
    for node in (node for tree in trees for node in tree.body):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant | ast.JoinedStr)
        ):
            names[node.targets[0].id] = _rendered(node.value, names)
    return [
        _rendered(call.args[0], names)
        for tree in trees
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id in ("ToolFailed", "EffectUnknown")
        and call.args
    ]


# Written apart from the rules, so a new message with these words cannot slip past them.
TROUBLE = re.compile(
    r"(?i)in time\b|timed out|stopped after|cannot resolve|too many requests|not answer"
)


def test_no_tool_error_about_time_or_the_network_is_unknown() -> None:
    texts = _tool_error_texts()
    troubled = [t for t in texts if TROUBLE.search(t)]
    assert len(texts) > 100 and len(troubled) >= 4  # the sweep still finds the messages
    assert [t for t in troubled if classify_error("t", t).category == "UNKNOWN"] == []


def test_only_trouble_at_the_endpoint_is_an_outage() -> None:
    def outage(text: str) -> bool:
        return is_outage(classify_error("fetch_url", text).category, text)

    assert outage(_fetch_error(_status(503, "Service Unavailable")))
    assert outage(_fetch_error(_status(429, "Too Many Requests")))
    assert outage(_fetch_error(TimeoutError("timed out")))
    assert outage("Error: ConnectionError: closed")
    for code in (401, 403, 404, 410):
        assert not outage(_fetch_error(_status(code, "No")))
    assert not outage("Error: that value is not valid.")


def test_a_kind_set_by_spa_wins_over_the_words() -> None:
    text = "Error: the request timed out."
    assert classify_error("fetch_url", text).category == "EXTERNAL_RATE_OR_BLOCK"
    said = classify_error("fetch_url", text, kind="INVALID_ARGS")
    assert said.category == "INVALID_ARGS"
    assert said.hint == classify_error("t", "Error: invalid arguments").hint
    assert said.signature == "fetch_url:INVALID_ARGS:request"
    assert classify_error("fetch_url", text, kind="UNKNOWN").category == "UNKNOWN"


def test_a_kind_keeps_the_hint_its_words_would_get() -> None:
    disabled = '[3] button "Send" is disabled, so nothing was pressed.'
    no_field = "No text field is labelled 'Nickname'."
    cases: tuple[tuple[str, ErrorKind], ...] = ((disabled, "STALE_STATE"), (no_field, "NOT_FOUND"))
    for text, kind in cases:
        assert classify_error("t", text, kind=kind) == classify_error("t", text)
    # Words that none of the kind's rules know get the kind's general hint.
    unworded = classify_error("t", "Something odd happened.", kind="NOT_FOUND")
    assert unworded.hint == classify_error("t", "Error: it does not exist").hint


def test_a_fix_saved_from_the_words_is_still_found_by_kind(tmp_path: Path) -> None:
    mem = Memory(tmp_path / "memory.db")
    try:
        text = "Error: file not found: C:\\x\\y.txt"
        saved = mem.episodes.save_error_fix(
            tool="read_file",
            error_signature=classify_error("read_file", text).signature,
            task_summary="missing file",
            lesson="Look in the Reports folder first.",
        )
        found, message, used = RecoveryAdvisor(mem).advise(
            "read_file", text, memory_paused=False, kind="NOT_FOUND"
        )
        assert used == saved
        assert found.category == "NOT_FOUND" and "Look in the Reports folder first." in message
    finally:
        mem.close()


def test_a_fix_saved_before_the_failure_had_a_kind_is_still_found(tmp_path: Path) -> None:
    mem = Memory(tmp_path / "memory.db")
    try:
        # Its signature token is a common word, so full-text search cannot find the fix.
        text = "Error: this widget offers nothing usable."
        words = classify_error("do_step", text)
        assert words.category == "UNKNOWN"
        saved = mem.episodes.save_error_fix(
            tool="do_step",
            error_signature=words.signature,
            task_summary="an earlier run",
            lesson="Open another view first.",
        )
        found, message, used = RecoveryAdvisor(mem).advise(
            "do_step", text, memory_paused=False, kind="ENVIRONMENT_MISSING"
        )
        assert used == saved and "Open another view first." in message
        assert found.signature.startswith("do_step:ENVIRONMENT_MISSING:")
    finally:
        mem.close()


def test_advice_uses_the_kind_it_is_given(tmp_path: Path) -> None:
    mem = Memory(tmp_path / "memory.db")
    try:
        found, message, _ = RecoveryAdvisor(mem).advise(
            "t", "Error: the page timed out.", memory_paused=True, repeat_count=2, kind="COVERED"
        )
        assert found.category == "COVERED"
        assert "[Recovery hint (COVERED):" in message and "still covered" in message
    finally:
        mem.close()


def test_a_tool_failure_says_nothing_until_spa_does() -> None:
    plain = ToolFailed("Error: no.")
    assert (plain.kind, plain.retry, plain.target) == (None, "no", "")
    assert str(plain) == "Error: no." and not str(ToolFailed())
    assert (plain.sent, plain.window, plain.entered) == ("", 0, False)
    said = ToolFailed("Error: no.", kind="NOT_FOUND", retry="read", target="notes.txt")
    assert (said.kind, said.retry, said.target) == ("NOT_FOUND", "read", "notes.txt")


def test_what_may_have_happened_is_never_repeated() -> None:
    unsure = EffectUnknown("Error: lost.", kind="EXTERNAL_RATE_OR_BLOCK", retry="read")
    assert isinstance(unsure, ToolFailed)
    assert unsure.retry == "no" and unsure.kind == "EXTERNAL_RATE_OR_BLOCK"


def test_the_kinds_are_the_categories_the_rules_know() -> None:
    assert set(get_args(ErrorKind)) == {rule[0] for rule in _RULES} | {"UNKNOWN"}
