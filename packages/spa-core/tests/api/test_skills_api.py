"""Skills through the companion's methods (ADR-0032): only the user changes them."""

from __future__ import annotations

from pathlib import Path

import pytest
from spa_core.storage.skills import SkillError, new_skill_text


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    application = Application(tmp_path)
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    return application


def _names(app) -> list[str]:
    return [t.name for t in app.tools.enabled()]


def test_new_skills_start_on_and_imported_ones_off(app, tmp_path: Path) -> None:
    assert "use_skill" not in _names(app)  # no skill on: no skill tools
    made = app.skill_save(new_skill_text("notes", "Write notes.", "Bullets."), None)
    assert made["enabled"] and app.settings.enabled_skills == ["notes"]
    assert {"use_skill", "read_skill_file", "run_skill_script"} <= set(_names(app))
    src = tmp_path / "import" / "pdf"
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text(new_skill_text("pdf", "PDF forms.", "x"), encoding="utf-8")
    imported = app.skill_import(str(src))
    assert imported["source"] == "imported" and not imported["enabled"]
    app.skill_set_enabled("pdf", True)
    assert app.settings.enabled_skills == ["notes", "pdf"]
    app.skill_set_enabled("notes", False)
    app.skill_delete("pdf")
    assert app.settings.enabled_skills == [] and "use_skill" not in _names(app)
    assert [s["name"] for s in app.skills_list()["skills"]] == ["notes"]


def test_renaming_keeps_the_switch(app) -> None:
    app.skill_save(new_skill_text("notes", "Write notes.", "Bullets."), None)
    app.skill_save(new_skill_text("meeting-notes", "Write notes.", "Bullets."), "notes")
    assert app.settings.enabled_skills == ["meeting-notes"]
    with pytest.raises(SkillError):
        app.skill_set_enabled("notes", True)


def test_the_skill_tools_only_read_and_run(app) -> None:
    """No tool creates, edits or deletes a skill: only the user can, from Settings."""
    names = {t.name for t in app._skill_tools}
    assert names == {"use_skill", "read_skill_file", "run_skill_script"}
    assert all(not t.writes({"name": "notes", "path": "SKILL.md"}) for t in app._skill_tools)
