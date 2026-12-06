"""Default apps and sites (ADR-0044): the tool SPA saves them with, the prompt that lists them,
the "did not name" guard that counts them, and the companion's methods."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.prompt import system_prompt
from spa_core.api.server import RpcError
from spa_core.config import Settings
from spa_core.tools.base import ToolFailed
from spa_model import ModelResponse


def test_spa_saves_a_default_with_its_tool(tools, memory) -> None:
    save = tools["set_default_app"]
    assert "memory" in save.side_effects
    out = save.run({"task": "Music", "url": "https://music.youtube.com", "browser": "Brave"})
    assert "Music → https://music.youtube.com in Brave" in out and "undo" in out
    assert memory.defaults()[0]["browser"] == "brave"
    with pytest.raises(ToolFailed, match="either an app or a website"):
        save.run({"task": "Email"})


def test_the_prompt_lists_the_defaults_and_how_to_keep_a_choice(memory) -> None:
    memory.set_default("Music", app="Spotify")
    memory.set_default("Email", url="https://mail.google.com", browser="brave")
    prompt = system_prompt(Settings(), defaults=memory.defaults())
    block = prompt.split("<default_apps>")[1].split("</default_apps>")[0]
    assert "- Email: the website https://mail.google.com in Brave" in block
    assert "- Music: the app Spotify" in block
    assert "set_default_app" in prompt
    assert prompt.index("<default_apps>") < len(prompt)
    paused = system_prompt(Settings(memory_paused=True), defaults=memory.defaults())
    assert "<default_apps>" in paused and "set_default_app" not in paused
    assert "<default_apps>" not in system_prompt(Settings(), defaults=[])


def test_a_request_naming_a_default_task_carries_that_default() -> None:
    """Small models follow a note on the message better than the system prompt (2026-12-06):
    a default whose task the user's words name goes with that task's message too."""
    from spa_core.agent.prompt import default_note

    defs = [
        {"task": "Email", "app": "", "url": "https://mail.example.com", "browser": "edge"},
        {"task": "Code editor", "app": "VS Code", "url": "", "browser": ""},
    ]
    note = default_note("Open my EMAIL please", defs)
    assert "Email: the website https://mail.example.com in Edge" in note and "VS Code" not in note
    assert "VS Code" in default_note("start my code editor", defs)
    assert "Email:" in default_note("check my emails", defs)  # a plural still names it
    assert default_note("open emailer.exe", defs) == ""  # whole words only
    assert default_note("anything else", defs) == ""


def test_a_default_counts_as_named_for_the_guard(tools, check) -> None:
    launch = tools["launch_app"]
    words = "play some music"
    assert check(launch, {"name": "Spotify"}, user_words=words).clarify
    assert (
        check(launch, {"name": "Spotify"}, user_words=words, chosen_apps="Spotify").clarify is None
    )


def test_the_agent_starts_the_default_app_without_asking(harness) -> None:
    def script(messages, tools):
        if not any(m.role == "tool" for m in messages):
            assert "- Music: the app Spotify" in messages[0].content
            return ModelResponse.of_call("launch_app", {"name": "Spotify"})
        return ModelResponse.of_text("Playing.")

    h = harness(script)
    h.memory.set_default("Music", app="Spotify")
    h.settings.approval_mode = "auto"
    h.agent.submit("play some music")
    h.wait_for("task.completed")
    results = [p.get("preview", "") for m, p in h.events if m in ("tool.finished", "tool.failed")]
    assert not any("did not name" in r for r in results), results


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core.app import Application

    application = Application(tmp_path)
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    return application


def _call(application, method: str, **params: Any) -> Any:
    return application.server._handlers[method](params)


def test_settings_list_set_and_delete_defaults(app) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    app.server.emit = lambda m, p: events.append((m, p))  # type: ignore[method-assign]
    listed = _call(app, "defaults.list")
    assert listed["defaults"] == [] and listed["starter"][0] == "Email"
    assert listed["browsers"] == {"edge": "Edge", "chrome": "Chrome", "brave": "Brave",
                                  "firefox": "Firefox"}  # fmt: skip
    _call(app, "defaults.set", task="Music", app="Spotify")
    assert _call(app, "defaults.list")["defaults"][0]["app"] == "Spotify"
    with pytest.raises(RpcError):
        _call(app, "defaults.set", task="Music", url="ftp://x")
    assert _call(app, "defaults.delete", task="Music")["deleted"]
    assert any(m == "memory.changed" for m, _ in events)
