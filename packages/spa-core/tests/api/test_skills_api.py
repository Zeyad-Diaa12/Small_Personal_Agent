"""Skills through the companion's methods (ADR-0032): only the user changes them."""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.state import TaskRun
from spa_core.api.handlers import RpcHandlers
from spa_core.api.server import RpcError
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


class Rpc:
    """The companion's methods, called as the server would call them."""

    def __init__(self, app) -> None:
        self.methods: dict[str, Any] = {}
        RpcHandlers(app).register(self)  # type: ignore[arg-type]

    def handle(self, name: str, fn: Any) -> None:
        self.methods[name] = fn

    def __call__(self, method: str, /, **params: Any) -> Any:
        return self.methods[method](params)


def _folder(
    tmp_path: Path, name: str, extra: str = "", files: dict[str, str] | None = None
) -> Path:
    src = tmp_path / "import" / name
    src.mkdir(parents=True, exist_ok=True)
    text = f"---\nname: {name}\ndescription: Secret words of {name}.\n{extra}---\nbody\n"
    (src / "SKILL.md").write_text(text, encoding="utf-8")
    for rel, content in (files or {}).items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(content, encoding="utf-8")
    return src


def _listed(app) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in app.skills_list()["skills"]}


def _trust(app, name: str) -> dict[str, Any]:
    return app.skill_trust(name, _listed(app)[name]["digest"], True)


def test_an_imported_skill_is_not_trusted_until_the_user_says_so(app, tmp_path: Path) -> None:
    app.skill_import(str(_folder(tmp_path, "pdf", files={"a.md": "one"})))
    one = _listed(app)["pdf"]
    assert (one["trusted"], one["listed"], one["not_listed"]) == (False, False, "off")
    app.skill_set_enabled("pdf", True)
    assert _listed(app)["pdf"]["not_listed"] == "not_trusted"
    with pytest.raises(SkillError, match="changed"):
        app.skill_trust("pdf", "0" * 64, True)
    with pytest.raises(SkillError, match="changed"):
        app.skill_trust("pdf", "", True)
    assert not _listed(app)["pdf"]["trusted"]
    trusted = _trust(app, "pdf")
    assert (trusted["trusted"], trusted["listed"], trusted["not_listed"]) == (True, True, "")
    assert app.settings.skills_trusted == {"pdf": trusted["digest"]}
    app.skill_trust("pdf", trusted["digest"], False)
    assert not _listed(app)["pdf"]["trusted"] and app.settings.skills_trusted == {"pdf": ""}


def test_a_change_of_the_files_ends_trust(app, tmp_path: Path) -> None:
    app.skill_import(str(_folder(tmp_path, "pdf", files={"a.md": "one"})))
    app.skill_set_enabled("pdf", True)
    seen = _trust(app, "pdf")["digest"]
    (app.skills.folder_of("pdf") / "a.md").write_text("two", encoding="utf-8")
    after = _listed(app)["pdf"]
    assert not after["trusted"] and after["not_listed"] == "not_trusted"
    with pytest.raises(SkillError, match="changed"):  # what the user saw is gone
        app.skill_trust("pdf", seen, True)


def test_saving_in_spa_keeps_trust_only_if_it_was_trusted(app, tmp_path: Path) -> None:
    app.skill_import(str(_folder(tmp_path, "pdf", files={"a.md": "one"})))
    text = app.skill_get("pdf")["text"]
    app.skill_save(text.replace("body", "better"), "pdf")  # never trusted: stays so
    assert not _listed(app)["pdf"]["trusted"]
    _trust(app, "pdf")
    app.skill_save(text.replace("body", "better still"), "pdf")
    assert _listed(app)["pdf"]["trusted"]
    app.skill_save(text.replace("name: pdf", "name: pdf-forms"), "pdf")  # renamed
    assert _listed(app)["pdf-forms"]["trusted"]
    assert set(app.settings.skills_trusted) == {"pdf-forms"}
    (app.skills.folder_of("pdf-forms") / "a.md").write_text("two", encoding="utf-8")
    app.skill_save(app.skill_get("pdf-forms")["text"] + "more\n", "pdf-forms")
    assert not _listed(app)["pdf-forms"]["trusted"]  # changed outside SPA first


def test_an_approved_patch_keeps_the_trust_it_had(app, tmp_path: Path) -> None:
    app.skill_import(str(_folder(tmp_path, "pdf")))

    def patch(body: str) -> None:
        text = app.skill_get("pdf")["text"]
        draft = app.skill_drafts.save_draft(
            kind="patch", name="pdf", description="Secret words of pdf.", reason="fix",
            text=text + body,
        )  # fmt: skip
        app.learning_service.approve_draft(draft.id)

    patch("- one\n")
    assert not _listed(app)["pdf"]["trusted"]
    _trust(app, "pdf")
    patch("- two\n")
    assert _listed(app)["pdf"]["trusted"]


def test_import_never_brings_trust(app, tmp_path: Path) -> None:
    src = _folder(tmp_path, "pdf")
    app.skill_import(str(src))
    digest = _trust(app, "pdf")["digest"]
    app.skill_delete("pdf")
    assert app.settings.skills_trusted == {}
    app.skill_import(str(src))
    assert _listed(app)["pdf"]["digest"] == digest and not _listed(app)["pdf"]["trusted"]


def test_an_archive_cannot_carry_its_own_trust(app, tmp_path: Path) -> None:
    src = _folder(tmp_path, "pdf")
    seen = app.skills.import_path(src)  # to know the digest an attacker would forge
    app.skills.delete("pdf")
    forged = f'{{"source": "yours", "trusted": "{seen.digest}", "skills_trusted": "{seen.digest}"}}'
    (src / ".spa.json").write_text(forged, encoding="utf-8")
    archive = tmp_path / "pdf.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for path in src.rglob("*"):
            z.write(path, path.relative_to(src).as_posix())
    imported = app.skill_import(str(archive))
    assert imported["source"] == "imported" and not imported["trusted"]
    # A note of SPA's own forged afterwards does not turn it into the user's skill.
    (app.skills.folder_of("pdf") / ".spa.json").write_text('{"source": "yours"}', encoding="utf-8")
    assert not _listed(app)["pdf"]["trusted"]
    (app.skills.folder_of("pdf") / ".spa.json").unlink()
    assert not _listed(app)["pdf"]["trusted"]


def test_the_users_own_skill_needs_no_trust(app) -> None:
    made = app.skill_save(new_skill_text("notes", "Write notes.", "Bullets."), None)
    assert made["trusted"] and made["listed"] and made["not_listed"] == ""
    assert app.skill_trust("notes", made["digest"], True)["trusted"]
    assert app.settings.skills_trusted == {}
    (app.skills.folder_of("notes") / "SKILL.md").write_text(
        new_skill_text("notes", "Write notes.", "Changed outside."), encoding="utf-8"
    )
    assert _listed(app)["notes"]["trusted"]


def test_skills_left_out_of_the_list_say_why(app) -> None:
    for i in range(40):
        app.skill_save(new_skill_text(f"s{i:02}", "Do a thing.", "b"), None)
    app.skill_set_enabled("s00", False)
    listed = _listed(app)
    assert listed["s00"]["not_listed"] == "off"
    assert listed["s01"]["listed"] and listed["s01"]["not_listed"] == ""
    assert listed["s39"]["not_listed"] == "too_many" and not listed["s39"]["listed"]


def test_the_list_names_the_tools_spa_does_not_have(app) -> None:
    text = (
        "---\nname: notes\ndescription: Write notes.\n"
        "allowed-tools: Read, Bash(git:*), read_file, ask_user, find_tools, "
        "browser_fill_profile, Teleport, mcp__x__y\n"
        "---\nbody\n"
    )
    app.skill_save(text, None)
    one = _listed(app)["notes"]
    assert one["allowed_tools"] == [
        "Read", "Bash", "read_file", "ask_user", "find_tools", "browser_fill_profile",
        "Teleport", "mcp__x__y",
    ]  # fmt: skip
    assert one["unknown_tools"] == ["Teleport", "mcp__x__y"]
    assert app.skill_get("notes")["unknown_tools"] == one["unknown_tools"]


def test_trust_is_an_rpc_and_no_settings_write_can_give_it(app, tmp_path: Path) -> None:
    rpc = Rpc(app)
    rpc("skills.import", path=str(_folder(tmp_path, "pdf")))
    digest = next(s for s in rpc("skills.list")["skills"] if s["name"] == "pdf")["digest"]
    with pytest.raises(RpcError):
        rpc("skills.trust", name="pdf", digest="0" * 64, on=True)
    with pytest.raises(RpcError):
        rpc("skills.trust", name="nope", digest=digest, on=True)
    assert rpc("skills.trust", name="pdf", digest=digest, on=True)["trusted"]
    before = dict(app.settings.skills_trusted)
    rpc("settings.patch", patch={"skills_trusted": {"pdf": "", "other": "0" * 64}})
    assert app.settings.skills_trusted == before
    full = app.settings.to_dict()
    del full["skills_trusted"]  # a companion that does not know the setting
    rpc("settings.set", settings=full)
    assert app.settings.skills_trusted == before


def test_the_reflector_sees_no_description_of_an_unchecked_skill(app, tmp_path: Path) -> None:
    app.skill_save(new_skill_text("notes", "Write notes.", "b"), None)
    app.skill_import(str(_folder(tmp_path, "pdf")))
    assert app.learning.installed_skills() == [
        ("notes", "Write notes."),
        ("pdf", "(imported, not checked yet)"),
    ]


def _teach(app: Any, tmp_path: Path) -> None:
    """Three clean tasks in which the lister skill lists a folder, as the agent runs them."""
    folder = tmp_path / "ok"
    app.settings.allowed_folders = [str(folder)]
    tools = {t.name: t for t in app.reflexes.recorder.wrap(app.tools.enabled())}
    for i in range(3):
        box = folder / f"box{i}"
        box.mkdir(parents=True)
        app.reflexes.task_starting()
        tools["use_skill"].run({"name": "lister"})
        tools["list_files"].run({"path": str(box)})
        run = TaskRun(
            f"t{i}", f"show what is in {box} now", f"k{i}",
            deadline=time.monotonic() + 60, record_change=lambda k, c: None,
        )  # fmt: skip
        run.completed, run.skills_used = True, ["lister"]
        app.reflexes.observe(run)
    app.reflexes.set_enabled("lister", True)


def _lister(body: str = "List the folder.", extra: str = "") -> str:
    return f"---\nname: lister\ndescription: List a folder.\n{extra}---\n{body}\n"


def test_an_edit_in_spa_sends_a_learned_reflex_back_to_the_model(app, tmp_path: Path) -> None:
    app.skill_save(_lister(), None)
    _teach(app, tmp_path)
    asked = f"show what is in {tmp_path / 'ok'} now"
    assert app.reflexes.match(asked) is not None
    app.skill_save(_lister("List the folder, newest first."), "lister")
    assert app.reflexes.match(asked) is None
    assert app.reflexes.list()[0]["learning_again"]


def test_a_reflex_saved_before_is_kept_when_spa_starts(app, tmp_path: Path) -> None:
    app.skill_save(_lister(extra="allowed-tools: Glob\n"), None)
    _teach(app, tmp_path)
    path = tmp_path / "reflexes.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    for entry in (saved["reflexes"]["lister"], *saved["runs"]["lister"]):
        entry.pop("digest")
    path.write_text(json.dumps(saved), encoding="utf-8")
    from spa_core.app import Application

    again = Application(tmp_path)
    assert again.reflexes.list()[0]["digest"] == again.skill_get("lister")["digest"]
    assert again.reflexes.match(f"show what is in {tmp_path / 'ok'} now") is not None


def test_the_history_of_every_skill_comes_in_one_call(app) -> None:
    """The Skills page would otherwise ask once per skill and hit the request limit."""
    rpc = Rpc(app)
    app.skill_save(new_skill_text("untouched", "Never patched.", "x"), None)
    assert rpc("learning.skill_history") == {"histories": {}}
    for name, times in (("notes", 2), ("errands", 1)):
        for n in range(times):
            app.skill_drafts.snapshot(name, f"version {n}")
    assert rpc("learning.skill_history") == {"histories": {"errands": 1, "notes": 2}}
    assert len(rpc("learning.skill_history", name="notes")["history"]) == 2
    assert rpc("learning.skill_history", name="untouched") == {"history": []}
