"""Browser use in the application (ADR-0040 §7): off by default, the user's sites saved."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from spa_core.app import Application
from spa_core.config import Settings


@pytest.fixture(autouse=True)
def _own_data_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings load from and save to the test's folder, never the user's."""
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))


def _names(app: Application) -> set[str]:
    return {t.name for t in app.tools.enabled()}


def test_browser_tools_are_offered_only_when_browser_use_is_on(tmp_path: Path) -> None:
    app = Application(tmp_path)
    assert "browser_open" not in _names(app)
    data = app.settings.to_dict()
    data["browser_use"] = True
    app.apply_settings(Settings.from_dict(data))
    assert {"browser_open", "browser_read", "browser_click", "browser_type"} <= _names(app)


def test_a_page_points_to_the_saved_details_only_when_the_task_may_use_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core import app as composed
    from spa_core.agent.state import TaskRun
    from spa_core.tools.builtin.browser.profile import NAME

    given: dict[str, Any] = {}
    monkeypatch.setattr(composed, "browser_tools_now", lambda *a, **k: given.update(k) or list)
    app = Application(tmp_path)
    may_fill = given["may_fill"]

    def running(initiator: str) -> TaskRun:
        return TaskRun(
            "t", "x", "k", deadline=0, record_change=lambda *a: None, initiator=initiator
        )

    assert may_fill()
    app.agent._active_run = running("watch")
    assert not may_fill()  # nobody is there to answer the card
    app.agent._active_run = run = running("user")
    assert may_fill()
    run.limit_tools("a skill", frozenset({"browser_open"}))
    assert not may_fill()
    app.agent._active_run = None
    app.settings.disabled_tools = [NAME]
    assert not may_fill()


def test_a_site_the_user_visits_is_saved_once(tmp_path: Path) -> None:
    app = Application(tmp_path)
    app._add_user_site("google.com")
    app._add_user_site("google.com")
    assert app.settings.user_sites == ["google.com"]
    assert Application(tmp_path).settings.user_sites == ["google.com"]


def test_a_page_that_hops_through_many_sites_saves_only_a_few(tmp_path: Path) -> None:
    """A page left open after a task could redirect through hundreds of sites to fill the
    list and push out the user's real ones (review, 2026-12-05): at most 10 a minute."""
    app = Application(tmp_path)
    for i in range(30):
        app._add_user_site(f"hop{i}.example")
    assert len(app.settings.user_sites) == 10


def test_a_finished_task_ends_the_browsers_task_mode(tmp_path: Path) -> None:
    app = Application(tmp_path)
    app.browser.task_running = True
    app._agent_event("task.completed", {"task_id": "t1"})
    assert app.browser.task_running is False


def test_the_users_sites_are_cleaned() -> None:
    s = Settings.from_dict({"user_sites": ["HTTPS://www.Mail.Google.com/x", "a b", 7, "bbc.co.uk"]})
    assert s.user_sites == ["mail.google.com", "bbc.co.uk"]
    assert Settings().browser_use is False


def _call(app: Application, method: str, **params: object) -> object:
    return app.server._handlers[method](params)


def test_clearing_browser_data_deletes_only_the_browser_profile(tmp_path: Path) -> None:
    app = Application(tmp_path)
    (tmp_path / "browser" / "Default").mkdir(parents=True)
    (tmp_path / "browser" / "Default" / "Cookies").write_text("x")
    (tmp_path / "notes.txt").write_text("keep")
    app._add_user_site("example.org")
    assert _call(app, "browser.clear_data") == {"cleared": True}
    assert not (tmp_path / "browser").exists()
    assert (tmp_path / "notes.txt").read_text() == "keep"
    assert app.settings.user_sites == ["example.org"]  # the list is the user's, kept


def test_browser_data_left_behind_is_an_error_not_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Application(tmp_path)
    monkeypatch.setattr(app.browser, "clear_data", lambda folders=None: False)
    with pytest.raises(ValueError, match="still in use"):
        app.browser_clear_data()
    assert "browser_data_cleared" not in [e["kind"] for e in app.audit.tail()]


def test_browser_status_says_whether_it_runs_and_lists_the_sites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.integrations.browser import installed

    monkeypatch.setattr(installed, "find_program", {"brave.exe": Path("C:/b/brave.exe")}.get)
    app = Application(tmp_path)
    app._add_user_site("example.org")
    assert _call(app, "browser.status") == {
        "running": False, "channel": None, "name": None, "signing_in": False,
        "installed": [{"id": "brave", "name": "Brave"}], "user_sites": ["example.org"],
    }  # fmt: skip
    # Signing in needs browser use on (ADR-0042 §3).
    with pytest.raises(ValueError, match="Turn on browser use"):
        app.browser_sign_in("https://accounts.google.com/")


def test_cancel_and_the_kill_switch_drop_queued_browser_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Application(tmp_path)
    dropped: list[str] = []
    monkeypatch.setattr(app.browser, "cancel_pending", lambda: dropped.append("x"))
    _call(app, "task.cancel")
    _call(app, "agent.stop")
    app.agent.unstop()
    assert dropped == ["x", "x"]


def test_downloads_and_filled_in_details_go_to_the_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.tools.builtin.browser import browser_tools_now

    seen: dict = {}

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return browser_tools_now(*args, **kwargs)

    monkeypatch.setattr("spa_core.app.browser_tools_now", spy)
    app = Application(tmp_path)
    seen["on_download"]({"by": "user", "site": "example.org", "file": "a.pdf", "saved": True})
    last = app.audit.tail()[-1]
    assert last["kind"] == "browser_download" and last["file"] == "a.pdf"
    seen["on_fill"]({"address": "https://example.org:443", "details": ["email"], "end": "done"})
    last = app.audit.tail()[-1]
    assert last["kind"] == "profile_filled" and last["details"] == ["email"]


def test_opening_the_window_needs_browser_use_on(tmp_path: Path) -> None:
    from spa_core.api.server import RpcError

    app = Application(tmp_path)
    with pytest.raises(RpcError, match="Turn on"):
        _call(app, "browser.open_window")


def test_the_tasks_sign_in_window_is_refused_when_no_task_waits(tmp_path: Path) -> None:
    app = Application(tmp_path)
    data = app.settings.to_dict()
    data["browser_use"] = True
    app.apply_settings(Settings.from_dict(data))
    with pytest.raises(ValueError, match="not waiting"):
        app.task_sign_in_window()


def test_closing_the_tasks_sign_in_window_continues_the_task(tmp_path: Path) -> None:
    import threading

    from spa_core.services.browser_service import BrowserService
    from spa_core.storage.audit import AuditLog

    closed = threading.Event()
    went_on = threading.Event()

    class Window:
        name = "Microsoft Edge"
        opened: list[str]

        def sign_in(self, url: str) -> str:
            self.opened.append(url)
            return self.name

        def wait_sign_in_closed(self) -> None:
            closed.wait(5)

        running = signing_in = False
        channel = None

    window = Window()
    window.opened = []
    settings = Settings.from_dict({"browser_use": True})
    service = BrowserService(
        tmp_path, window,  # type: ignore[arg-type]
        get_settings=lambda: settings, apply_settings=lambda s: None,
        settings_lock=threading.RLock(), agent_busy=lambda: True,
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )  # fmt: skip
    service.sign_in_for_task("https://site.example/in", on_closed=went_on.set)
    assert window.opened == ["https://site.example/in"]  # even while the task is busy
    assert not went_on.wait(0.2)
    closed.set()  # the user closed the window
    assert went_on.wait(5)
