"""A skill's numbers follow how its tasks end (ADR-0079)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.learning.coordinator import LearningCoordinator
from spa_core.agent.skills import SkillBook
from spa_core.agent.state import TaskRun
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillStore
from spa_core.tools.builtin.skills import skill_tools
from spa_model import ModelResponse, ToolCall


def _coordinator(h: Any, store: SkillStore, tmp_path: Path) -> LearningCoordinator:
    return LearningCoordinator(
        settings=lambda: h.settings,
        backend=lambda: None,
        memory=h.memory,
        skills=store,
        drafts=SkillDraftStore(tmp_path / "skills"),
        known_tools=lambda: set(),
        mask_secrets=lambda text: text,
        audit=h.audit,
        emit=lambda m, p: None,
    )


def _ended(end: str, *, doubted: bool = False, skills: tuple[str, ...] = ("notes",)) -> TaskRun:
    run = TaskRun("t1", "write it up", "k", deadline=0.0, record_change=lambda k, c: None)
    run.end = end
    run.asked = end == "asked"
    run.cancelled = end == "stopped"
    run.completed = end in ("done", "steps", "time")
    run.doubted = doubted or end in ("steps", "time")
    run.skills_used = list(skills)
    return run


def _counts(h: Any, name: str = "notes") -> tuple[int, int] | None:
    stats = h.memory.skill_stats.get(name)
    return (stats["successes"], stats["failures"]) if stats else None


@pytest.mark.parametrize(
    ("end", "doubted", "expected"),
    [
        ("done", False, (1, 0)),
        ("done", True, (0, 1)),
        ("steps", False, (0, 1)),
        ("time", False, (0, 1)),
        ("error", False, (0, 1)),
        ("stopped", False, None),
        ("stopped", True, None),
        ("asked", False, None),
        ("model", False, None),
        ("model", True, None),
        ("auth_expired", False, None),
    ],
)
def test_how_a_task_ends_is_what_a_skill_is_counted_by(
    harness: Any, tmp_path: Path, end: str, doubted: bool, expected: tuple[int, int] | None
) -> None:
    h = harness([])
    store = SkillStore(tmp_path / "skills")
    _coordinator(h, store, tmp_path).on_task_finished(_ended(end, doubted=doubted))
    assert _counts(h) == expected


def test_each_skill_counts_once_for_a_task(harness: Any, tmp_path: Path) -> None:
    h = harness([])
    learning = _coordinator(h, SkillStore(tmp_path / "skills"), tmp_path)
    learning.on_task_finished(_ended("done", skills=("notes", "notes", "tides")))
    assert _counts(h) == (1, 0) and _counts(h, "tides") == (1, 0)


def _use(name: str) -> ModelResponse:
    return ModelResponse(tool_calls=(ToolCall("use_skill", {"name": name}),))


def _read(path: str) -> ModelResponse:
    return ModelResponse(tool_calls=(ToolCall("read_skill_file", {"name": "notes", "path": path}),))


@pytest.mark.parametrize(
    ("script", "max_steps", "expected"),
    [
        ([_use("notes"), ModelResponse.of_text("Done.")], 10, (1, 0)),
        ([_use("notes"), _read("SKILL.md"), _read("SKILL.md")], 2, (0, 1)),
    ],
)
def test_a_task_the_agent_ran_is_counted_by_its_end(
    harness: Any, tmp_path: Path, script: list, max_steps: int, expected: tuple[int, int]
) -> None:
    store = SkillStore(tmp_path / "skills")
    store.save("---\nname: notes\ndescription: Keep notes.\n---\nSteps.\n")
    h = harness(
        script,
        extra=skill_tools(store, lambda: ["notes"]),
        skills=SkillBook(store, lambda: ["notes"]),
    )
    h.settings.max_steps = max_steps
    learning = _coordinator(h, store, tmp_path)
    h.agent._on_task_finished = learning.on_task_finished
    h.agent.submit("write it up")
    h.wait_for("task.completed")
    end = time.monotonic() + 5
    while _counts(h) is None and time.monotonic() < end:
        time.sleep(0.01)
    assert _counts(h) == expected
