"""SPA's own browser session (ADR-0040 §1)."""

from __future__ import annotations

import os
import subprocess
import threading
import time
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
def test_a_window_closed_before_spa_noticed_starts_again(
    session: BrowserSession, local_site: str
) -> None:
    """When the user closes the window, Playwright hears of it only at the next call
    (review, 2026-12-05). That call opens the browser again instead of failing."""
    session.task_running = True
    _goto(session, f"{local_site}/index.html")
    session.call(lambda ctx: ctx.close())
    session._closed = False  # the close event has not been seen yet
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


def test_a_call_that_timed_out_never_runs_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job still waiting when its call gave up must not run after Cancel (review,
    2026-12-05). No browser needed: the jobs never touch the context."""
    s = BrowserSession(tmp_path / "p", headless=True)
    monkeypatch.setattr(s, "_context", lambda: None)
    release, ran = threading.Event(), []
    first = threading.Thread(target=lambda: s.call(lambda ctx: release.wait(5)))
    first.start()
    time.sleep(0.2)  # the first job holds the browser's thread
    with pytest.raises(TimeoutError):
        s.call(lambda ctx: ran.append("late"), timeout=0.2)
    release.set()
    first.join()
    s.call(lambda ctx: None)  # the thread has moved past the timed-out job
    assert ran == []
    s.close()


def test_cancel_drops_jobs_that_have_not_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = BrowserSession(tmp_path / "p", headless=True)
    monkeypatch.setattr(s, "_context", lambda: None)
    release, ran, errors = threading.Event(), [], []
    first = threading.Thread(target=lambda: s.call(lambda ctx: release.wait(5)))
    first.start()
    time.sleep(0.2)

    def waiting() -> None:
        try:
            s.call(lambda ctx: ran.append("queued"))
        except Exception as exc:
            errors.append(type(exc).__name__)

    second = threading.Thread(target=waiting)
    second.start()
    time.sleep(0.2)
    s.cancel_pending()  # the user pressed Cancel or the kill switch
    release.set()
    first.join()
    second.join(5)
    assert ran == [] and errors == ["CancelledError"]
    s.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses to delete an open file")
def test_clearing_data_says_when_a_file_could_not_be_deleted(tmp_path: Path) -> None:
    """A cookie file another program holds must not be reported as cleared (review,
    2026-12-05)."""
    s = BrowserSession(tmp_path / "p", headless=True)
    cookies = tmp_path / "p" / "Default" / "Cookies"
    cookies.parent.mkdir(parents=True)
    cookies.write_text("x")
    with cookies.open():
        assert s.clear_data() is False
    assert s.clear_data() is True
    assert not (tmp_path / "p").exists()


def test_no_browser_gives_a_clear_error(tmp_path: Path) -> None:
    s = BrowserSession(tmp_path / "p", headless=True, channels=("no-such-browser",))
    with pytest.raises(BrowserUnavailable, match=r"could not start no-such-browser.*Settings"):
        s.call(lambda ctx: None)
    s.close()


def test_a_chosen_browser_that_is_missing_points_to_settings(tmp_path: Path) -> None:
    s = BrowserSession(tmp_path / "p", headless=True, launches=list)
    with pytest.raises(BrowserUnavailable, match=r"not installed.*Settings > Browser"):
        s.call(lambda ctx: None)
    s.close()


def test_signing_in_opens_a_plain_window_and_holds_the_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Google refuses sign-in in a browser that software controls (ADR-0042 §3): the user
    signs in in a normal window on SPA's profile; until they close it SPA's tools wait."""
    from spa_core.integrations.browser.installed import Launch

    started: list[list[str]] = []

    class Window:
        open = True

        def __init__(self, args: list[str]) -> None:
            started.append(args)

        def poll(self) -> int | None:
            return None if Window.open else 0

    monkeypatch.setattr("spa_core.integrations.browser.session.subprocess.Popen", Window)
    profile = tmp_path / "browser-brave"
    brave = Launch("Brave", profile, program=Path("C:/Brave/brave.exe"), executable=Path("x"))
    s = BrowserSession(tmp_path / "p", headless=True, launches=lambda: [brave])
    assert s.sign_in("https://accounts.google.com/") == "Brave"
    args = started[0]
    assert args[0] == str(Path("C:/Brave/brave.exe")) and f"--user-data-dir={profile}" in args
    assert args[-1] == "https://accounts.google.com/"
    assert not any("automation" in a or "remote-debugging" in a for a in args)
    assert s.signing_in and profile.is_dir()
    with pytest.raises(BrowserUnavailable, match="open for the user to sign in"):
        s.call(lambda ctx: None)
    assert not s.clear_data([profile])  # its files are open
    s.sign_in("javascript:alert(1)")  # already open: nothing more is started
    assert len(started) == 1
    Window.open = False
    assert not s.signing_in
    s.close()
