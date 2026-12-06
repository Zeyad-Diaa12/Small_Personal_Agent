"""Which browser SPA drives, and its profile folder (ADR-0042)."""

from __future__ import annotations

from pathlib import Path

import pytest
from spa_core.integrations.browser import installed


@pytest.fixture
def programs(monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    found = {
        "msedge.exe": Path("C:/Edge/msedge.exe"),
        "brave.exe": Path("C:/Brave/brave.exe"),
    }
    monkeypatch.setattr(installed, "find_program", found.get)
    return found


def test_each_browser_gets_spas_own_profile_folder(programs, tmp_path: Path) -> None:
    edge = installed.launches("edge", tmp_path)
    assert [(x.name, x.profile, x.channel) for x in edge] == [
        ("Microsoft Edge", tmp_path / "browser", "msedge")  # ADR-0040's folder, kept
    ]
    (brave,) = installed.launches("brave", tmp_path)
    assert brave.profile == tmp_path / "browser-brave" and brave.channel is None
    assert brave.executable == brave.program == programs["brave.exe"]
    assert installed.profiles(tmp_path) == [
        tmp_path / "browser", tmp_path / "browser-chrome", tmp_path / "browser-brave",
    ]  # fmt: skip


def test_automatic_is_edge_then_chrome(programs, tmp_path: Path) -> None:
    assert [x.name for x in installed.launches("auto", tmp_path)] == [
        "Microsoft Edge", "Google Chrome",
    ]  # fmt: skip
    assert [x.name for x in installed.launches("???", tmp_path)] == [
        "Microsoft Edge", "Google Chrome",
    ]  # fmt: skip


def test_only_installed_browsers_are_offered(programs) -> None:
    assert installed.installed() == ["edge", "brave"]


def test_brave_that_is_not_installed_cannot_be_started(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(installed, "find_program", lambda name: None)
    assert installed.launches("brave", tmp_path) == []


def test_the_setting_accepts_only_known_browsers() -> None:
    from spa_core.config import Settings

    assert Settings(browser="brave").browser == "brave"
    assert Settings(browser="firefox").browser == "auto"
