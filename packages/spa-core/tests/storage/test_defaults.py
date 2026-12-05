"""Default apps and sites for kinds of tasks (ADR-0044), in memory.db."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.storage import memory as mem
from spa_core.storage.memory import Memory, MemoryRefused


def test_a_default_is_an_app_or_a_site_in_a_browser(memory: Memory) -> None:
    memory.set_default("Music", app="Spotify")
    memory.set_default("email", url="https://mail.google.com", browser="Brave")
    assert memory.defaults() == [
        {"task": "email", "app": "", "url": "https://mail.google.com", "browser": "brave"},
        {"task": "Music", "app": "Spotify", "url": "", "browser": ""},
    ]
    # The same task in another case replaces it, keeping the user's latest spelling.
    memory.set_default("MUSIC", url="https://music.youtube.com")
    assert [d["task"] for d in memory.defaults()] == ["email", "MUSIC"]
    assert memory.delete_default("music") and not memory.delete_default("music")
    assert [d["task"] for d in memory.defaults()] == ["email"]


@pytest.mark.parametrize(
    "bad",
    [
        {"task": "Music"},  # neither an app nor a site
        {"task": "Music", "app": "Spotify", "url": "https://open.spotify.com"},  # both
        {"task": "", "app": "Spotify"},
        {"task": "x" * 41, "app": "Spotify"},
        {"task": "Music", "app": "x" * 81},
        {"task": "Music", "url": "file:///C:/x.html"},
        {"task": "Music", "url": "javascript:alert(1)"},
        {"task": "Music", "url": "https://a.example/" + "x" * 200},
        {"task": "Music", "url": "https://a.example", "browser": "Netscape"},
        {"task": "Music", "app": "Spotify", "browser": "Brave"},  # a browser is for sites
        {"task": "Bank", "url": "https://bank.example/?password=hunter2"},
    ],
)
def test_bad_defaults_are_refused(memory: Memory, bad: dict[str, Any]) -> None:
    task = bad.pop("task")
    with pytest.raises(MemoryRefused):
        memory.set_default(task, **bad)
    assert memory.defaults() == []


def test_at_most_thirty_defaults(memory: Memory) -> None:
    for i in range(mem.MAX_DEFAULTS):
        memory.set_default(f"Task {i}", app="Notepad")
    with pytest.raises(MemoryRefused):
        memory.set_default("One more", app="Notepad")
    memory.set_default("Task 0", app="Word")  # changing one still works


def test_a_default_spa_saved_can_be_undone(memory: Memory) -> None:
    changes: list[dict[str, Any]] = []
    memory.listener = changes.append
    memory.set_default("Music", app="Spotify")  # the user's, in Settings: no Undo
    memory.set_default("Music", url="https://music.youtube.com", browser="brave", by_agent=True)
    mine, spa = changes
    assert "change_id" not in mine
    assert spa["action"] == "default" and spa["task"] == "Music"
    assert spa["text"] == "Music → https://music.youtube.com in Brave"
    assert memory.undo(spa["change_id"])
    assert memory.defaults()[0]["app"] == "Spotify"
    memory.set_default("Notes", app="Notepad", by_agent=True)
    assert memory.undo(changes[-1]["change_id"]) and len(memory.defaults()) == 1


def test_forget_everything_clears_the_defaults(memory: Memory) -> None:
    memory.set_default("Music", app="Spotify")
    memory.forget_everything()
    assert memory.defaults() == []


def test_the_starter_tasks(memory: Memory) -> None:
    assert mem.STARTER_TASKS[:2] == ("Email", "Music") and "Web browser" in mem.STARTER_TASKS
