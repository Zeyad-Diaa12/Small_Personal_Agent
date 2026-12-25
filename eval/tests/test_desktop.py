"""The real-app suite's own logic (ADR-0035 §5); running it needs a desktop and a model."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from spa_eval import desktop
from spa_eval.cli import build_parser
from spa_eval.desktop import Run, Task

CALC = Task("c", "multiply", "calculator", answer="888", state="Display is 888")
NOTE = Task("n", "type", "pad", state="eggs")
ASK = Task("q", "read", "pad", answer="room 12", note="x")


def test_scratch_cleanup_retries_a_busy_file_and_refuses_other_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.tempfile, "gettempdir", lambda: str(tmp_path))
    target = tmp_path / "spa-desktop-fixture"
    target.mkdir()
    (target / "chats.db").write_text("test")
    calls = []
    remove = desktop.shutil.rmtree

    def busy_once(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("busy")
        remove(path)

    monkeypatch.setattr(desktop.shutil, "rmtree", busy_once)
    with pytest.raises(desktop.DesktopError):
        desktop._cleanup_scratch(tmp_path)
    desktop._cleanup_scratch(target)
    assert calls == [target, target] and not target.exists()


def test_only_window_actions_and_starting_apps_are_approved() -> None:
    assert desktop.answer_for("computer__click") == "approve"
    assert desktop.answer_for("launch_app") == "approve"
    for tool in ("run_command", "write_file", "open_url", "mcp__x__y"):
        assert desktop.answer_for(tool) == "reject"
    # A Test Pad task: only actions on the Test Pad's process (2026-12-04, ADR-0038).
    assert desktop.answer_for("computer__click", 7, {7}) == "approve"
    assert desktop.answer_for("computer__type_text", 8, {7}) == "reject"
    assert desktop.answer_for("computer__type_text", None, {7}) == "reject"
    assert desktop.answer_for("launch_app", 7, {7}) == "reject"


def test_a_run_passes_only_when_the_app_and_the_answer_agree() -> None:
    shown = '- [8] Text "Display is 888"'
    assert desktop.judge(CALC, "It shows 888.", shown) == (True, True, True)
    assert desktop.judge(CALC, "It shows 888.", "Display is 3,510") == (False, True, False)
    assert desktop.judge(CALC, "It shows 888.", None) == (False, True, False)  # window gone
    assert desktop.judge(CALC, "I could not.", "Display is 888")[0] is False
    assert desktop.judge(NOTE, "", 'value="Shopping list: eggs"') == (True, None, True)
    assert desktop.judge(ASK, "It says: meeting in Room 12.", None) == (True, True, None)


def test_the_summary_counts_passes_per_task() -> None:
    runs = [
        Run(
            "a",
            1,
            passed=True,
            seconds=10,
            tools=["x"] * 4,
            model_s=6.0,
            steps=3,
            approvals=1,
            failure_kind="passed",
        ),
        Run(
            "a",
            2,
            passed=False,
            seconds=20,
            tools=["x"] * 20,
            model_s=14.0,
            steps=9,
            approvals=2,
            failure_kind="step_limit",
        ),
        Run("b", 1, passed=True, seconds=3, tools=["x"], failure_kind="passed"),
    ]
    s = desktop.summarize(runs)
    assert s["passed"] == 2 and s["runs"] == 3
    assert s["tasks"]["a"] == {
        "passed": 1, "runs": 2, "mean_tools": 12.0, "median_tools": 12.0,
        "mean_seconds": 15.0, "median_seconds": 15.0,
        "median_model_s": 10.0, "median_steps": 6.0, "approvals": 3,
        "failure_kinds": {"step_limit": 1},
    }  # fmt: skip


def test_failure_kind_covers_every_value() -> None:
    cases = {
        "passed": {"passed": True},
        "wrong_result": {
            "passed": False,
            "end": "completed",
            "answer": "Done.",
            "expected_submission": True,
            "got_any_submission": True,
        },
        "nothing_arrived": {
            "passed": False,
            "end": "completed",
            "answer": "All sent.",
            "expected_submission": True,
            "got_any_submission": False,
        },
        "step_limit": {
            "passed": False,
            "end": "completed",
            "last_answer_reason": "this is the step limit (20 steps) for one task",
        },
        "time_limit": {"passed": False, "end": "timeout"},
        "tool_errors": {
            "passed": False,
            "end": "completed",
            "last_answer_reason": "3 steps in a row failed",
            "errors": [{"tool": "browser_click", "error": "not found"}],
        },
        "asked_user": {"passed": False, "end": "completed", "outcome": "asked"},
        "rejected_by_policy": {
            "passed": False,
            "end": "completed",
            "blocked": ["run_command"],
        },
        "model_error": {
            "passed": False,
            "end": "failed",
            "answer": "The model returned no answer. Try again.",
        },
        "suite_error": {
            "passed": False,
            "end": "completed",
            "suite_error": True,
        },
    }
    assert set(cases) == set(desktop.FAILURE_KINDS)
    for expected, kwargs in cases.items():
        assert desktop.classify_failure(**kwargs) == expected, expected
    left = desktop.classify_failure(passed=False, left_site="https://example.com")
    assert left == "wrong_result"


def test_recoveries_counts_failed_call_followed_by_working_same_family() -> None:
    outcomes = [
        ("browser_click", False),
        ("browser_read", True),
        ("computer__click", False),
        ("computer__click", False),
        ("computer__fill", True),
        ("read_file", False),
        ("write_file", True),
    ]
    assert desktop.count_recoveries(outcomes) == 2
    assert desktop.count_recoveries([]) == 0
    assert desktop.count_recoveries([("browser_click", True)]) == 0


def test_audit_slice_reads_only_new_entries(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"
    audit.write_text(
        json.dumps({"kind": "tool_check", "decision": "deny", "tool": "old"}) + "\n",
        encoding="utf-8",
    )
    mark = desktop.audit_mark(audit)
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "last_answer", "reason": "this is the step limit"}) + "\n")
        fh.write("not json\n")
        fh.write(json.dumps({"kind": "tool_result", "tool": "browser_click", "ok": True}) + "\n")
    rows = desktop.read_audit_since(audit, mark)
    assert [r["kind"] for r in rows] == ["last_answer", "tool_result"]
    assert desktop.read_audit_since(tmp_path / "missing.jsonl", (0, 0)) == []
    audit.replace(tmp_path / "audit.1.jsonl")  # the log rotated during the task
    audit.write_text(json.dumps({"kind": "task_completed"}) + "\n", encoding="utf-8")
    rows = desktop.read_audit_since(audit, mark)
    assert [r["kind"] for r in rows] == ["last_answer", "tool_result", "task_completed"]


def test_matching_digits_in_a_different_number_are_not_a_correct_result() -> None:
    item = desktop.Task("value", "Read the value", "pad", answer="42", state="Value 42")
    assert desktop.judge(item, "It says 42.", "Value 42")[0]
    for wrong in ("142", "420", "42.6", "1,042", "-42"):
        assert not desktop.judge(item, wrong, "Value 42")[0]
    assert not desktop.judge(item, "42", "Value 420")[0]


def test_a_longer_name_is_not_the_name_that_was_asked_for() -> None:
    """A note saved as plan.txt.txt once passed for plan.txt (2026-12-22)."""
    item = desktop.Task("save", "Save it", "pad", state="Saved as plan.txt")
    for right in ('Text "Saved as plan.txt"', "Saved as plan.txt.", "Saved as plan.txt"):
        assert desktop.judge(item, "", right)[0]
    for wrong in ("Saved as plan.txt.txt", "Saved as plan.txt2", "Saved as plan.txtold"):
        assert not desktop.judge(item, "", wrong)[0]
    assert desktop.judge(item, "", "Saved as plan.txt.txt, then Saved as plan.txt")[0]


def test_the_scratch_config_starts_with_computer_use_off_and_manual_approvals() -> None:
    # Computer use is turned on after the warm-up, so the warm-up cannot reach a window.
    c = desktop.config_for(Path("m.gguf"), Path("llama-server.exe"), "qwen3.5-4b", 99, 16384,
                           20, None)  # fmt: skip
    assert c["computer_use"] is False and c["approval_mode"] == "manual"
    assert c["allowed_folders"] == []
    assert c["model"]["gguf_path"] == "m.gguf" and "vision" not in c["model"]
    seeing = desktop.config_for(Path("m.gguf"), Path("s.exe"), "qwen3.5-4b", 99, 16384, 20,
                                Path("mmproj.gguf"))  # fmt: skip
    assert seeing["model"]["vision"] == {"qwen3.5-4b": True}
    assert seeing["model"]["projectors"] == {"qwen3.5-4b": "mmproj.gguf"}


def test_the_task_window_is_found_by_title() -> None:
    listing = {
        "windows": [
            {"pid": 1, "window_id": 10, "title": "Settings", "is_on_screen": True},
            {"pid": 1, "window_id": 11, "title": "Calculator", "is_on_screen": True},
            {"pid": 2, "window_id": 20, "title": "SPA Test Pad"},
        ]
    }
    assert desktop.find_window(listing, "calculator") == (1, 11)
    assert desktop.find_window(listing, "pad") == (2, 20)
    assert desktop.find_window({"windows": []}, "calculator") is None


def test_the_driver_check_reads_the_task_window_with_privacy_kept() -> None:
    calls: list[list[str]] = []

    def fake(argv: list[str]) -> str:
        calls.append(argv)
        if argv[1] == "list_windows":
            return json.dumps({"windows": [{"pid": 1, "window_id": 11, "title": "Calculator"}]})
        return json.dumps({"tree_markdown": '- [8] Text "Display is 888"'})

    shown = desktop.Driver(Path("cua-driver.exe"), run=fake).shown("calculator")
    assert shown is not None and "Display is 888" in shown
    assert json.loads(calls[1][2]) == {"pid": 1, "window_id": 11, "include_screenshot": False}
    assert desktop.DRIVER_ENV["CUA_DRIVER_RS_TELEMETRY_ENABLED"] == "0"
    assert desktop.Driver(Path("x"), run=lambda a: "not json").shown("calculator") is None


def test_the_cli_offers_the_desktop_suite() -> None:
    args = build_parser().parse_args(
        ["desktop", "--gguf", "m.gguf", "--llama-server", "s.exe", "--task", "calc_sqrt"]
    )
    assert args.command == "desktop" and args.task == ["calc_sqrt"] and args.repeat == 3
    assert {t.name for t in desktop.TASKS} >= {"calc_multiply", "pad_replace", "pad_form"}
    # Everyday editors reopen the user's own documents: the suite uses its own window.
    assert all(t.app in ("calculator", "pad", "desk") for t in desktop.TASKS)
    assert desktop.PAD_SCRIPT.is_file()


def test_the_harder_tasks_use_the_full_test_pad(monkeypatch) -> None:
    """ADR-0038: menus, a second window, tabs, a list, a message box and a late control."""
    full = {t.name for t in desktop.TASKS if t.scene == "full"}
    assert full >= {"pad_tab_order", "pad_save_as", "pad_late_install", "pad_confirm_clear"}
    assert all(t.scene in ("simple", "full") and t.app == "pad" for t in desktop.TASKS
               if t.scene == "full")  # fmt: skip
    assert all(t.state for t in desktop.TASKS if t.scene == "full")  # the app shows the result
    script = desktop.PAD_SCRIPT.read_text(encoding="utf-8")
    assert "'simple', 'full'" in script and "WriteAll" not in script  # nothing goes to disk
    started: list[list[str]] = []
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda argv, **kw: started.append(argv))
    desktop.open_pad("hello", "full")
    assert started[0][-4:] == ["-Note", "hello", "-Scene", "full"]


def test_a_test_pad_left_open_is_noticed() -> None:
    """A Test Pad left open made the model work in the wrong window (2026-12-04)."""
    listing = {"windows": [{"pid": 9, "window_id": 3, "title": "SPA Test Pad"}]}
    assert desktop.pad_open(desktop.Driver(Path("x"), run=lambda a: json.dumps(listing)))
    assert not desktop.pad_open(desktop.Driver(Path("x"), run=lambda a: '{"windows": []}'))


def test_a_web_window_passes_only_when_its_form_got_exactly_what_was_asked() -> None:
    """Text that only shows in the window, a wrong value and a second sending all fail."""
    task = next(t for t in desktop.TASKS if t.name == "desk_part")
    assert task.received is not None
    form, wanted = task.received
    for sent, ok in (
        ([], False),
        ([(form, wanted)], True),
        ([(form, wanted | {"shelf": ""})], False),
        ([(form, wanted | {"shelf": "C4."})], True),  # the sentence's own full stop
        ([("other", wanted)], False),
        ([(form, wanted), (form, wanted)], False),
    ):
        assert desktop.got(SimpleNamespace(submissions=sent), task) is ok  # type: ignore[arg-type]
    assert desktop.judge(task, "Saved it.", desktop.RECEIVED)[0]
    assert not desktop.judge(task, "Saved it.", "the form is not right")[0]


def test_the_desk_tasks_ask_for_what_their_pages_have() -> None:
    """A task once asked for a part that the page does not list (2026-12-12)."""
    pages = Path(desktop.__file__).with_name("web_fixtures") / "pages" / "desk"
    for task in (t for t in desktop.TASKS if t.app == "desk"):
        assert (pages / task.page).is_file() and task.received is not None
    part = next(t for t in desktop.TASKS if t.name == "desk_part")
    assert part.received is not None
    page = (pages / part.page).read_text(encoding="utf-8")
    kinds = json.loads(page.split("const kinds = ")[1].split(";")[0])
    kind, number = part.received[1]["name"].split()
    at = int(number) - 100
    assert kinds[at % 6] == kind and 0 <= at < 60 and part.received[1]["stock"] == str(at * 3)
