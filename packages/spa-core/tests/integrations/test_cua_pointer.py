"""SPA's own pointer (ADR-0071): where SPA is about to act, and only then. No window is touched."""

from __future__ import annotations

from typing import Any

from spa_core.config import Settings
from spa_core.integrations import cua_grounding as g
from spa_core.integrations import private_windows

from .test_cua_fill import Desk, fill, opened


def _watch(driver) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    driver.pointer = seen.append
    return seen


def test_filling_a_field_points_at_it_first_then_says_it_worked(monkeypatch) -> None:
    desk = Desk()
    driver, tool = opened(desk, monkeypatch)
    seen = _watch(driver)
    fill(tool, {"Topic": "Lunch"})
    assert [e["phase"] for e in seen] == ["aim", "done"]
    aim, done = seen
    assert aim["action"] == "type" and (aim["width"], aim["height"]) == (300, 24)
    assert aim["pid"] == 1 and aim["window_id"] == 2
    assert done["ok"] is True
    # Nothing the field holds or is called leaves the core with it.
    assert "Lunch" not in str(seen) and "Topic" not in str(seen)


def test_a_control_with_no_place_on_the_screen_is_not_pointed_at(monkeypatch) -> None:
    desk = Desk()
    driver, _ = opened(desk, monkeypatch)
    seen = _watch(driver)
    read = driver.adapt(desk.tool("get_window_state"))
    assert read is not None
    read.run({"pid": 1, "window_id": 2})
    click = driver.adapt(desk.tool("click"))
    assert click is not None and click.prepare is not None
    click.run(click.prepare({"pid": 1, "window_id": 2, "label": "People"}))
    assert seen == []  # the made-up form gives its buttons no rectangle


def test_a_failing_pointer_never_stops_the_action(monkeypatch) -> None:
    desk = Desk()
    driver, tool = opened(desk, monkeypatch)

    def broken(event: dict[str, Any]) -> None:
        raise RuntimeError("companion gone")

    driver.pointer = broken
    assert "Topic" in fill(tool, {"Topic": "Lunch"})
    assert desk.state["Topic"] == "Lunch"


def test_the_pointer_is_on_unless_turned_off() -> None:
    assert Settings().computer_pointer is True
    assert Settings.from_dict({"computer_pointer": False}).computer_pointer is False
    assert Settings.from_dict({"computer_pointer": "no"}).computer_pointer is True
    assert Settings.from_dict(Settings(computer_pointer=False).to_dict()).computer_pointer is False


def test_the_companion_gets_whole_pixels(monkeypatch) -> None:
    desk = Desk()
    driver, _ = opened(desk, monkeypatch)
    seen = _watch(driver)
    row = g.Row(4, "Button", "Open", frame=(100.4, 50.0, 40.0, 20.6))  # type: ignore[arg-type]
    assert driver._show_pointer("click", {"pid": 1, "window_id": 2}, row)
    assert [seen[0][k] for k in ("x", "y", "width", "height")] == [100, 50, 40, 21]
    assert all(type(seen[0][k]) is int for k in ("x", "y", "width", "height"))


def test_the_pointer_window_is_never_listed_to_the_model() -> None:
    listing = (
        "Windows:\n"
        '- spa-companion.exe (pid 9) "SPA pointer" [window_id: 90]\n'
        '- spa-companion.exe (pid 9) "SPA" [window_id: 91]\n'
        '- notepad.exe (pid 10) "SPA pointer notes.txt - Notepad" [window_id: 100]'
    )
    assert private_windows.hide_private_lines(listing).splitlines() == [
        "Windows:",
        '- spa-companion.exe (pid 9) "SPA" [window_id: 91]',
        '- notepad.exe (pid 10) "SPA pointer notes.txt - Notepad" [window_id: 100]',
    ]
