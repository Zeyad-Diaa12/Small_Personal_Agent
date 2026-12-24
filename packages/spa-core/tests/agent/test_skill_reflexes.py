"""A learned reflex belongs to the skill's files it was learned from, and stays inside the
skill's list (ADR-0079)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.agent.reflex import ReflexCompiler
from spa_core.agent.state import TaskRun
from spa_core.storage.audit import AuditLog
from spa_core.tools.base import Tool, object_schema, tool

Now = dict[str, tuple[str, frozenset[str] | None]]


def _tools() -> list[Tool]:
    return [
        tool(name, "A tool of the test.", object_schema([]), risk="read_only", run=run)
        for name, run in (("use_skill", lambda a: "Steps."), ("count_box", lambda a: "3 items"))
    ]


class Desk:
    def __init__(self, tmp_path: Path, now: Now | None = None) -> None:
        self.path = tmp_path / "reflexes.json"
        self.now: Now = {"lister": ("first", None)} if now is None else now
        self.boxes = 0
        self.compiler = self.load()

    def load(self, skill_now: Callable[[str], Any] | None = None) -> ReflexCompiler:
        self.compiler = ReflexCompiler(
            self.path,
            enabled_skills=lambda: ["lister"],
            audit=AuditLog(self.path.with_name("audit.jsonl")),
            skill_now=skill_now or self.now.get,
        )
        self.tools = {t.name: t for t in self.compiler.recorder.wrap(_tools())}
        return self.compiler

    def task(self, *, change: str | None = None) -> None:
        """One clean task with the skill; ``change`` edits its files and loads it again."""
        self.boxes += 1
        box = f"box{self.boxes}"
        self.compiler.task_starting()
        self.tools["use_skill"].run({"name": "lister"})
        self.tools["count_box"].run({"box": box})
        if change:
            self.now["lister"] = (change, None)
            self.tools["use_skill"].run({"name": "lister"})
        run = TaskRun(
            "t", f"count what is in {box} now", "k",
            deadline=time.monotonic() + 60, record_change=lambda k, c: None,
        )  # fmt: skip
        run.completed, run.skills_used = True, ["lister"]
        self.compiler.observe(run)

    def taught(self) -> Desk:
        for _ in range(3):
            self.task()
        self.compiler.set_enabled("lister", True)
        return self

    def runs(self) -> bool:
        return self.compiler.match("count what is in shelf9 now") is not None

    def learning_again(self) -> bool:
        return self.compiler.list()[0]["learning_again"]


def test_a_reflex_keeps_the_digest_it_was_learned_from(tmp_path: Path) -> None:
    desk = Desk(tmp_path).taught()
    assert desk.runs() and not desk.learning_again()
    assert desk.compiler.list()[0]["digest"] == "first"


def test_a_changed_skill_is_left_to_the_model_until_three_runs_teach_it_again(
    tmp_path: Path,
) -> None:
    desk = Desk(tmp_path).taught()
    desk.now["lister"] = ("second", None)
    assert not desk.runs() and desk.learning_again()
    desk.task()
    desk.task()
    assert not desk.runs()
    desk.task()
    # The same steps, learned from the new files: the user's switch stays as they set it.
    assert desk.runs() and not desk.learning_again()


def test_runs_of_different_files_are_not_put_together(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.task()
    desk.task()
    desk.now["lister"] = ("second", None)
    desk.task()
    assert desk.compiler.list() == []


def test_a_task_in_which_the_skill_changed_teaches_nothing(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    for digest in ("second", "first", "second"):  # the same two each time
        desk.task(change=digest)
    assert desk.compiler.list() == []


def test_a_step_outside_the_skills_list_is_left_to_the_model(tmp_path: Path) -> None:
    desk = Desk(tmp_path).taught()
    desk.now["lister"] = ("first", frozenset({"read_file"}))
    assert not desk.runs() and desk.learning_again()
    desk.now["lister"] = ("first", frozenset({"count_box"}))
    assert desk.runs()


def test_a_skill_that_is_gone_runs_no_reflex(tmp_path: Path) -> None:
    desk = Desk(tmp_path).taught()
    del desk.now["lister"]
    assert not desk.runs()


def test_a_reflex_saved_before_takes_the_present_digest_once(tmp_path: Path) -> None:
    desk = Desk(tmp_path).taught()
    saved = json.loads(desk.path.read_text(encoding="utf-8"))
    for entry in (saved["reflexes"]["lister"], *saved["runs"]["lister"]):
        entry.pop("digest")
    desk.path.write_text(json.dumps(saved), encoding="utf-8")
    desk.load()
    assert desk.runs()
    # Kept at once: a later change is seen also by the next start of SPA.
    desk.now["lister"] = ("second", None)
    desk.load()
    assert not desk.runs()
