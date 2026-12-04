"""The profile and facts through the companion's methods (ADR-0036)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.server import RpcError


@pytest.fixture
def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    def make():
        application = Application(tmp_path)
        application._start_mcp = lambda: None  # type: ignore[method-assign]
        return application

    return make


def _call(app, method: str, **params: Any) -> Any:
    return app.server._handlers[method](params)


def test_the_old_name_setting_moves_into_the_profile_once(make_app, tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(json.dumps({"user_name": "Sam Example"}))
    app = make_app()
    assert app.memory.profile()["name"] == "Sam Example"
    assert app.settings.user_name == ""
    assert json.loads((tmp_path / "config.json").read_text())["user_name"] == ""
    app.memory.set_profile("name", "")
    app.memory.close()
    assert make_app().memory.profile()["name"] == ""  # not moved again


def test_a_name_the_profile_refuses_stays_in_settings(make_app, tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(json.dumps({"user_name": "Pin Example"}))
    app = make_app()
    assert app.memory.profile()["name"] == "" and app.settings.user_name == "Pin Example"


def test_settings_edit_the_profile_and_facts(make_app) -> None:
    app = make_app()
    events: list[tuple[str, dict[str, Any]]] = []
    app.server.emit = lambda m, p: events.append((m, p))  # type: ignore[method-assign]
    fields = _call(app, "profile.get")["fields"]
    assert [f["key"] for f in fields][:2] == ["name", "preferred_name"]
    assert {f["key"]: f["agent"] for f in fields}["reply_style"] is False
    assert {f["key"]: f["choices"] for f in fields}["pronouns"] == ["he/him", "she/her"]
    _call(app, "profile.set", key="reply_style", value="Short answers, please.")
    assert app.memory.profile()["reply_style"] == "Short answers, please."
    with pytest.raises(RpcError):
        _call(app, "profile.set", key="name", value="x" * 200)

    note = _call(app, "memory.add", text="Vegetarian")["id"]
    assert _call(app, "memory.list")["notes"][0]["source"] == "you"
    assert _call(app, "memory.update", id=note, text="Vegan")["updated"]
    with pytest.raises(RpcError):
        _call(app, "memory.update", id=note, text="my password is x")
    assert _call(app, "memory.delete", id=note)["deleted"]
    changes = [p for m, p in events if m == "memory.changed"]
    assert changes and not any("change_id" in p for p in changes)  # the user's, no chat Undo

    _call(app, "memory.add", text="Has a cat")
    _call(app, "memory.forget_everything")
    assert _call(app, "memory.list")["notes"] == []
    assert app.memory.profile()["reply_style"] == ""


def test_the_memory_file_stays_off_limits_to_tools(make_app, tmp_path: Path) -> None:
    app = make_app()
    read = app.tools.by_name()["read_file"]
    from spa_core.policy import Grants, decide

    d = decide(read, {"path": str(tmp_path / "memory.db")}, allowed_folders=[str(tmp_path)],
               overrides={}, grants=Grants(), own_data=tmp_path)  # fmt: skip
    assert d.action == "deny"
