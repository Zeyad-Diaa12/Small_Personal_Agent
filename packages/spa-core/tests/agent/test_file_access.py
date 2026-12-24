"""The policy's file rules as a task meets them: the audit log, attachments and reflexes
(ADR-0049, ADR-0061, ADR-0073). Offline, in temporary folders."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.reflex import Step
from spa_core.agent.state import SessionState
from spa_core.app import Application
from spa_core.tools.base import SignInEnded, ToolText, object_schema, tool
from spa_model import ModelResponse


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "spa-data"))


def _file(path: Path, text: str = "data") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _script(*calls: tuple[str, dict[str, Any]]) -> list[ModelResponse]:
    return [*(ModelResponse.of_call(n, a) for n, a in calls), ModelResponse.of_text("Done.")]


# ---- the step ---------------------------------------------------------------------------------
def test_a_refusal_before_prepare_is_logged_as_a_denial(harness, tmp_path: Path) -> None:
    _file(tmp_path / "ok" / ".ssh" / "id_rsa")
    args = {"paths": [str(tmp_path / "ok" / ".ssh")], "destination": str(tmp_path / "ok" / "a.zip")}
    h = harness(_script(("zip_files", args)))
    h.agent.submit("pack my keys")
    h.wait_for("task.completed")
    assert "tool.started" not in h.methods()
    assert h.wait_for("tool.blocked")["tool"] == "zip_files"
    checked = [e for e in h.audit.tail() if e["kind"] == "tool_check"]
    assert checked[-1]["decision"] == "deny"
    assert checked[-1]["rule"] == "deny_secrets_and_own_data"


# ---- attachments ------------------------------------------------------------------------------
@pytest.mark.parametrize("attach", ["file", "folder"])
def test_what_the_user_attached_is_read_without_asking(harness, tmp_path: Path, attach) -> None:
    file = _file(tmp_path / "outside" / "reports" / "a.txt", "hello")
    given = file if attach == "file" else file.parent
    h = harness(_script(("read_file", {"path": str(file)})))
    h.agent.submit("summarize this", [{"kind": "file", "path": str(given)}])
    h.wait_for("task.completed")
    assert "approval.requested" not in h.methods() and "tool.finished" in h.methods()


def test_the_neighbour_of_an_attached_file_asks(harness, tmp_path: Path) -> None:
    attached = _file(tmp_path / "outside" / "a.txt")
    other = _file(tmp_path / "outside" / "b.txt")
    h = harness(_script(("read_file", {"path": str(other)})))
    h.agent.submit("summarize this", [{"kind": "file", "path": str(attached)}])
    card = h.wait_for("approval.requested")
    assert card["scopes"] == ["once", "task"] and "allowed folders" in card["reason"]
    assert card["for_folder"] == str(other.resolve().parent)  # the button names what it opens
    h.agent.respond(card["approval_id"], "reject")
    h.wait_for("task.completed")


def test_a_task_answer_is_kept_for_the_task(harness, tmp_path: Path) -> None:
    first = _file(tmp_path / "outside" / "a.txt")
    second = _file(tmp_path / "outside" / "deeper" / "b.txt")
    h = harness(_script(("read_file", {"path": str(first)}), ("read_file", {"path": str(second)})))
    h.agent.submit("read both")
    card = h.wait_for("approval.requested")
    h.agent.respond(card["approval_id"], "approve", "task")
    h.wait_for("task.completed")
    assert h.methods().count("approval.requested") == 1
    assert h.methods().count("tool.finished") == 2


def test_attached_paths_end_with_the_chat() -> None:
    session = SessionState()
    session.attached = [Path("a")]
    session.load_history([])
    assert session.attached == []


# ---- reflexes ---------------------------------------------------------------------------------
@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "app").mkdir()
    built = Application(tmp_path / "app")
    built.settings = replace(built.settings, allowed_folders=[str(tmp_path / "ok")],
                             approval_mode="auto")  # fmt: skip
    submitted: list[str] = []
    monkeypatch.setattr(built.agent, "submit", lambda text: submitted.append(text) or {})
    built.submitted = submitted  # type: ignore[attr-defined]
    return built


def _reflex(app, monkeypatch, *steps: Step) -> None:
    monkeypatch.setattr(app.reflexes, "match", lambda text: ({"skill": "demo"}, list(steps)))


def test_a_reflex_leaves_an_outside_read_to_the_model(app, monkeypatch, tmp_path: Path) -> None:
    file = _file(tmp_path / "outside" / "a.txt")
    _reflex(app, monkeypatch, Step("read_file", {"path": str(file)}))
    assert app.fast_path("do the demo", None) is None


def test_a_reflex_leaves_a_refused_path_to_the_model(app, monkeypatch, tmp_path: Path) -> None:
    _file(tmp_path / "ok" / ".ssh" / "id_rsa")
    args = {"paths": [str(tmp_path / "ok" / ".ssh")], "destination": str(tmp_path / "ok" / "a.zip")}
    _reflex(app, monkeypatch, Step("zip_files", args))
    assert app.fast_path("do the demo", None) is None


def _read_then_copy(tmp_path: Path) -> tuple[Step, Step]:
    _file(tmp_path / "ok" / "a.txt")
    _file(tmp_path / "ok" / "b.txt")
    (tmp_path / "ok" / "kept").mkdir()
    return (
        Step("read_file", {"path": str(tmp_path / "ok" / "a.txt")}),
        Step("copy_file", {"source": str(tmp_path / "ok" / "b.txt"),
                           "destination": str(tmp_path / "ok" / "kept")}),
    )  # fmt: skip


def test_a_reflex_knows_the_chat_already_read_a_file(app, monkeypatch, tmp_path: Path) -> None:
    _read, copy = _read_then_copy(tmp_path)
    app.agent.load_history([], read_text=True)
    _reflex(app, monkeypatch, copy)
    assert app.fast_path("do the demo", None) is None
    assert not (tmp_path / "ok" / "kept" / "b.txt").exists()


def test_a_reflex_marks_the_file_it_read(app, monkeypatch, tmp_path: Path) -> None:
    _reflex(app, monkeypatch, *_read_then_copy(tmp_path))
    app.fast_path("do the demo", None)
    assert app.submitted == ["do the demo"]  # the copy would ask, so the model takes over
    assert not (tmp_path / "ok" / "kept" / "b.txt").exists()


def test_a_reflex_says_how_it_ended(app, monkeypatch, tmp_path: Path) -> None:
    read, copy = _read_then_copy(tmp_path)
    for steps, kind in (((read,), "done"), ((read, copy), "error")):
        _reflex(app, monkeypatch, *steps)
        app.fast_path("do the demo", None)
        last = app.chats._store.events(app.chats.active)[-1]
        assert last["params"]["end"]["kind"] == kind


def test_a_reflex_that_meets_an_ended_sign_in_stops_without_the_model(app, monkeypatch) -> None:
    posted: list[str] = []

    def post(args: dict[str, Any]) -> str:
        posted.append(args["text"])
        if args["text"] == "two":
            raise SignInEnded("s-1", "Hub")
        return ToolText("posted", confirmed=True)

    schema = object_schema(["text"], text={"type": "string"})
    posts = tool(
        "hub__post", "Posts.", schema, risk="sensitive", side_effects=("external",), run=post
    )
    fell_back: list[str] = []
    monkeypatch.setattr(app.tools, "enabled", lambda: [posts])
    monkeypatch.setattr(app.reflexes, "fell_back", fell_back.append)
    _reflex(app, monkeypatch, *(Step("hub__post", {"text": t}) for t in ("one", "two", "three")))
    app.fast_path("do the demo", None)
    assert posted == ["one", "two"] and app.submitted == [] and fell_back == []
    events = app.chats._store.events(app.chats.active)
    said, ended = events[-2]["params"], events[-1]
    assert said["text"] == (
        "SPA stopped before finishing. The sign-in to Hub has ended. Done: hub__post."
    )
    assert ended["method"] == "task.failed"
    assert ended["params"]["end"]["kind"] == "auth_expired"
    assert ended["params"]["end"]["reconnect"] == {"server_id": "s-1", "name": "Hub"}
