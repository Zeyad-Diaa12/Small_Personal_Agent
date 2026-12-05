"""SPA's own browser session (ADR-0040 §1)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from spa_core.integrations.browser.session import (
    BrowserSession,
    BrowserUnavailable,
    registrable_domain,
)


def _goto(session: BrowserSession, url: str) -> str:
    """Open ``url`` in SPA's tab and return the page title."""

    def go(ctx: object) -> str:
        session.page().goto(url)
        return session.page().title()

    return session.call(go)


def test_registrable_domain() -> None:
    assert registrable_domain("https://mail.google.com/x") == "google.com"
    assert registrable_domain("https://www.bbc.co.uk/news") == "bbc.co.uk"
    assert registrable_domain("http://127.0.0.1:8000/a") == "127.0.0.1"
    assert registrable_domain("https://localhost/") == "localhost"
    assert registrable_domain("about:blank") == ""


@pytest.mark.browser
def test_it_opens_a_local_page_in_spas_profile(session: BrowserSession, local_site: str) -> None:
    session.task_running = True
    assert _goto(session, f"{local_site}/index.html") == "Home"
    assert any(session.profile.iterdir())  # the profile folder is SPA's own


@pytest.mark.browser
def test_tabs_lists_open_pages(session: BrowserSession, local_site: str) -> None:
    session.task_running = True
    _goto(session, f"{local_site}/index.html")
    assert [t[1] for t in session.tabs()] == ["Home"]


@pytest.mark.browser
def test_a_closed_window_starts_again(session: BrowserSession, local_site: str) -> None:
    session.task_running = True
    _goto(session, f"{local_site}/index.html")
    session.call(lambda ctx: ctx.close())  # the user closed SPA's window
    assert _goto(session, f"{local_site}/next.html") == "Next"


@pytest.mark.browser
def test_pages_the_user_visits_without_a_task_are_recorded(
    session: BrowserSession, local_site: str
) -> None:
    session.task_running = True
    _goto(session, f"{local_site}/index.html")
    assert session.seen == []  # type: ignore[attr-defined]
    session.task_running = False
    _goto(session, f"{local_site}/next.html")
    assert session.seen == ["127.0.0.1"]  # type: ignore[attr-defined]


TASKLIST = str(Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "tasklist.exe")


def _edge_pids() -> set[int]:
    out = subprocess.run(  # noqa: S603 - a fixed system program, fixed arguments
        [TASKLIST, "/FI", "IMAGENAME eq msedge.exe", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, check=False,
    ).stdout  # fmt: skip
    return {int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"msedge')}


@pytest.mark.browser
@pytest.mark.skipif(not Path("C:/Windows").is_dir(), reason="checks Windows processes")
def test_spa_profile_runs_beside_the_users_edge(session: BrowserSession, local_site: str) -> None:
    before = _edge_pids()
    session.task_running = True
    _goto(session, f"{local_site}/index.html")
    assert session.pid() is not None and session.pid() not in before
    session.close()
    assert before - _edge_pids() == set()  # none of the user's Edge processes was stopped


def test_no_browser_gives_a_clear_error(tmp_path: Path) -> None:
    s = BrowserSession(tmp_path / "p", headless=True, channels=("no-such-browser",))
    with pytest.raises(BrowserUnavailable, match="Microsoft Edge or Google Chrome"):
        s.call(lambda ctx: None)
    s.close()
