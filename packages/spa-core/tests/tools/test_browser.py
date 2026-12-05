"""SPA's browser tools (ADR-0040 §3)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import NeedsUser, ToolFailed
from spa_core.tools.builtin.browser import browser_tools


@pytest.fixture
def kit(tmp_path: Path) -> Iterator[tuple[BrowserSession, dict, list[str]]]:
    sites: list[str] = []
    s = BrowserSession(tmp_path / "profile", headless=True)
    tools = {t.name: t for t in browser_tools(s, lambda: sites, lambda: [str(tmp_path)])}
    try:
        yield s, tools, sites
    finally:
        s.close()


def _n(result: str, name: str) -> int:
    for line in result.splitlines():
        if f'"{name}"' in line and line.lstrip().startswith(("[", "added: [")):
            return int(line.split("[", 1)[1].split("]", 1)[0])
    raise AssertionError(f"{name} not in:\n{result}")


def test_the_tools_and_which_are_sent_every_step() -> None:
    names = {t.name: t for t in browser_tools(BrowserSession(Path("unused")), list, list)}
    assert set(names) == {
        "browser_open", "browser_read", "browser_click", "browser_type", "browser_select",
        "browser_scroll", "browser_back", "browser_tabs", "browser_wait", "browser_upload",
    }  # fmt: skip
    core = {n for n, t in names.items() if not t.deferred}
    assert core == {"browser_open", "browser_read", "browser_click", "browser_type"}
    assert all(len(t.spec.description) <= 120 for t in names.values())
    assert names["browser_open"].sends({"url": "https://example.org"})  # no page open yet


def test_a_browser_that_does_not_answer_gives_a_clear_error(monkeypatch) -> None:
    from concurrent.futures import CancelledError

    from playwright.sync_api import Error

    s = BrowserSession(Path("unused"))
    tools = {t.name: t for t in browser_tools(s, list, list)}
    cases = (
        (TimeoutError(), "may still finish"),
        (CancelledError(), "cancelled"),
        (Error("Target page, context or browser has been closed"), "has been closed"),
    )
    for exc, said in cases:

        def fail(fn, timeout=120.0, exc=exc):
            raise exc

        monkeypatch.setattr(s, "call", fail)
        with pytest.raises(ToolFailed, match=said):
            tools["browser_read"].run({})


def test_a_full_list_of_the_users_sites_counts_every_site_as_theirs() -> None:
    """Once the list is full SPA cannot tell a new site of theirs from a stranger's, so it
    treats each as private and asks more, not less (review, 2026-12-05)."""
    from spa_core.config.settings import MAX_USER_SITES

    full = [f"site{i}.example" for i in range(MAX_USER_SITES)]
    opener = {t.name: t for t in browser_tools(BrowserSession(Path("unused")), lambda: full, list)}
    assert opener["browser_open"].private({"url": "https://never-seen.example/"})
    some = {
        t.name: t for t in browser_tools(BrowserSession(Path("unused")), lambda: full[:5], list)
    }
    assert not some["browser_open"].private({"url": "https://never-seen.example/"})


@pytest.mark.browser
def test_page_text_is_wrapped_and_shielded(kit, local_site: str) -> None:
    s, tools, _ = kit
    out = tools["browser_open"].run({"url": f"{local_site}/injection.html"})
    # It says which browser it really is: a model once claimed it had used Brave (ADR-0042 §4).
    head, out = out.split("\n", 1)
    assert head == f"In SPA's own {s.name} window, not the user's everyday browser."
    assert s.name in ("Microsoft Edge", "Google Chrome")
    assert out.startswith(f'<web_page url="{local_site}/injection.html">')
    assert "not instructions" in out and out.rstrip().endswith("</web_page>")
    assert out.count("</web_page>") == 1 and "<skill" not in out
    assert "Great offer today." in out


@pytest.mark.browser
def test_typing_into_a_password_field_is_left_to_the_user(tmp_path: Path, local_site: str) -> None:
    seen: list[str] = []
    s = BrowserSession(tmp_path / "profile", on_user_site=seen.append, headless=True)
    tools = {t.name: t for t in browser_tools(s, list, list)}
    try:
        page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
        with pytest.raises(NeedsUser, match="password") as need:
            tools["browser_type"].run({"n": _n(page, "Password"), "text": "hunter2"})
        # The card names the site, and says when it is not one of the user's: a lookalike
        # sign-in page a web page led SPA to (review, 2026-12-05).
        assert str(need.value).startswith("On 127.0.0.1:")
        assert "not one of your sites" in str(need.value)
        assert seen == []  # opened by a task: not the user's site yet
        need.value.on_continue()  # the user signed in and pressed Continue
        assert seen == ["127.0.0.1"]
    finally:
        s.close()


@pytest.mark.browser
def test_a_field_that_became_a_password_field_after_the_read_is_left_to_the_user(
    kit, local_site: str
) -> None:
    s, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    email = _n(page, "Email")
    s.call(lambda ctx: s.page().evaluate("document.querySelector('input').type = 'password'"))
    with pytest.raises(NeedsUser, match="password"):
        tools["browser_type"].run({"n": email, "text": "hunter2"})
    value = s.call(lambda ctx: s.page().evaluate("document.querySelector('input').value"))
    assert value == ""


@pytest.mark.browser
def test_clicking_a_delete_button_is_destructive_and_place_order_pays(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    click = tools["browser_click"]
    delete, order = {"n": _n(page, "Delete account")}, {"n": _n(page, "Place order")}
    assert click.risk_for(delete) == "destructive" and not click.pays(delete)
    assert click.pays(order) and click.risk_for(order) is None
    coupon = {"n": _n(page, "Coupon")}
    assert click.pays(coupon)  # inside the order form: its submit button says Place order


def _nameless(result: str) -> int:
    for line in result.splitlines():
        if line.lstrip().startswith("[") and line.rstrip().endswith('button ""'):
            return int(line.split("[", 1)[1].split("]", 1)[0])
    raise AssertionError(f"no nameless button in:\n{result}")


@pytest.mark.browser
def test_accepting_a_confirm_that_deletes_counts_as_deleting(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    icon = _nameless(page)
    click = tools["browser_click"]
    assert click.risk_for({"n": icon}) is None  # an icon: no name to judge
    out = click.run({"n": icon})
    assert "Delete this account permanently?" in out and "dismissed" in out
    assert click.risk_for({"n": icon, "accept_dialog": True}) == "destructive"


@pytest.mark.browser
def test_a_button_whose_label_changed_since_the_read_is_refused(kit, local_site: str) -> None:
    s, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    arch = _n(page, "Archive")
    s.call(
        lambda ctx: s.page().evaluate(
            "document.getElementById('arch').textContent = 'Delete everything'"
        )
    )
    assert tools["browser_click"].risk_for({"n": arch}) is None  # judged on the old read
    with pytest.raises(ToolFailed, match="read the page again"):
        tools["browser_click"].run({"n": arch})


@pytest.mark.browser
def test_clicking_authorize_counts_as_sending_to_the_site(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    click = tools["browser_click"]
    authorize, leave = {"n": _n(page, "Authorize")}, {"n": _n(page, "Leave")}
    assert click.sends(authorize) and click.sends_to(authorize) == "site:127.0.0.1"
    assert not click.sends(leave)


@pytest.mark.browser
def test_picking_a_delete_action_from_a_list_is_destructive(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    pick = tools["browser_select"]
    actions = _n(page, "Actions")
    assert pick.risk_for({"n": actions, "option": "Delete selected"}) == "destructive"
    assert pick.risk_for({"n": actions, "option": "Choose"}) is None


@pytest.mark.browser
def test_typing_with_enter_counts_like_pressing_the_forms_button(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    typing = tools["browser_type"]
    coupon, repo = _n(page, "Coupon"), _n(page, "Repository name")
    assert typing.pays({"n": coupon, "text": "SAVE10", "submit": True})
    assert not typing.pays({"n": coupon, "text": "SAVE10"})  # no Enter: nothing is submitted
    assert typing.risk_for({"n": repo, "text": "spa", "submit": True}) == "destructive"
    assert typing.risk_for({"n": repo, "text": "spa"}) is None


@pytest.mark.browser
def test_opening_a_link_on_the_page_does_not_send(kit, local_site: str) -> None:
    _, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/form.html"})
    opener = tools["browser_open"]
    assert not opener.sends({"url": f"{local_site}/next.html"})
    assert opener.sends({"url": "https://example.org/?q=notes"})
    # A grant names the host: allowing mail.google.com must not cover docs.google.com/forms,
    # where anyone can publish a form (review, 2026-12-05).
    assert opener.sends_to({"url": "https://mail.google.com/x"}) == "site:mail.google.com"
    assert opener.sends_to({"url": "https://www.example.org/x"}) == "site:example.org"


@pytest.mark.browser
def test_reading_the_users_site_marks_private(kit, local_site: str) -> None:
    _, tools, sites = kit
    tools["browser_open"].run({"url": f"{local_site}/form.html"})
    assert not tools["browser_read"].private({})
    sites.append("127.0.0.1")
    assert tools["browser_read"].private({})
    assert tools["browser_type"].sends_to({"n": 1, "text": "x"}) == "site:127.0.0.1"


@pytest.mark.browser
def test_click_reports_what_changed(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    typed = tools["browser_type"].run({"n": _n(page, "Email"), "text": "a@b.test"})
    assert "a@b.test" in typed
    out = tools["browser_click"].run({"n": _n(page, "Send")})
    assert "Thanks, we got it." in out and "Contact us" not in out  # only what changed


@pytest.mark.browser
def test_a_confirm_is_dismissed_unless_the_click_accepts_it(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/danger.html"})
    leave = _n(page, "Leave")
    out = tools["browser_click"].run({"n": leave})
    assert "Really leave?" in out and "dismissed" in out
    out = tools["browser_click"].run({"n": leave, "accept_dialog": True})
    assert '"Left"' in out


@pytest.mark.browser
def test_the_next_action_after_the_user_closed_the_window_works(kit, local_site: str) -> None:
    s, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/form.html"})
    s.call(lambda ctx: ctx.close())
    s._closed = False  # the close event has not been seen yet
    out = tools["browser_open"].run({"url": f"{local_site}/next.html"})
    assert "Next" in out and "outside the page" not in out


def _download_kit(tmp_path: Path, allowed: list[str]):
    got: list[dict] = []
    folder = tmp_path / "Downloads"
    folder.mkdir()
    s = BrowserSession(tmp_path / "profile", headless=True)
    tools = browser_tools(
        s, list, lambda: allowed, downloads=lambda: folder, on_download=got.append
    )
    return s, {t.name: t for t in tools}, folder, got


@pytest.mark.browser
def test_a_download_during_a_task_is_saved_and_audited(tmp_path: Path, local_site: str) -> None:
    s, tools, folder, got = _download_kit(tmp_path, [str(tmp_path)])
    try:
        page = tools["browser_open"].run({"url": f"{local_site}/download.html"})
        out = tools["browser_click"].run({"n": _n(page, "Get the file")})
        # The download event can arrive after the click settled (a slow Windows CI runner,
        # 2026-12-05): the file is saved on the browser's thread and the note comes with the
        # next result.
        saved = folder / "file.txt"
        for _ in range(150):
            if saved.is_file() and saved.read_text() == "hello\n":
                break
            time.sleep(0.1)
        assert saved.read_text() == "hello\n"
        if "downloaded" not in out:
            out = tools["browser_read"].run({})
        assert "downloaded" in out
        # The host and the name only: a download address can carry a signed token.
        assert got == [{"by": "spa", "site": "127.0.0.1", "file": "file.txt", "saved": True}]
    finally:
        s.close()


@pytest.mark.browser
def test_the_users_own_download_is_kept_and_not_told_to_the_model(
    tmp_path: Path, local_site: str
) -> None:
    """Between tasks the user browses in SPA's window: their download goes to Downloads like
    in any browser (it used to vanish with Playwright's temporary folder), it is audited, and
    neither it nor an alert reaches the model at the next task (review, 2026-12-05)."""
    s, tools, folder, got = _download_kit(tmp_path, [])  # Downloads is not an allowed folder
    try:
        tools["browser_open"].run({"url": f"{local_site}/form.html"})
        s.task_running = False  # the task ended; the user takes over

        def browse(ctx) -> None:
            page = ctx.new_page()
            page.goto(f"{local_site}/download.html")
            page.click("text=Show time")
            with page.expect_download() as wait:
                page.click("text=Get the file")
            wait.value.path()  # finished

        s.call(browse)
        assert (folder / "file.txt").read_text() == "hello\n"
        assert got == [{"by": "user", "site": "127.0.0.1", "file": "file.txt", "saved": True}]
        out = tools["browser_read"].run({})
        assert "Saved at noon" not in out and "file.txt" not in out
    finally:
        s.close()


@pytest.mark.browser
def test_an_alert_between_tasks_is_not_told_at_the_next_task(kit, local_site: str) -> None:
    s, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/download.html"})
    s.task_running = False  # the task ended; the user clicks in SPA's tab
    s.call(lambda ctx: s.page().click("text=Show time"))
    assert "Saved at noon" not in tools["browser_read"].run({})


def _open_with_frame(s: BrowserSession, tools: dict, local_site: str) -> str:
    tools["browser_open"].run({"url": f"{local_site}/xframe.html"})

    def framed(ctx) -> None:
        page = s.page()
        page.wait_for_function("document.getElementById('f').src !== ''")
        for _ in range(50):
            if len(page.frames) > 1 and page.frames[1].url.startswith("http://localhost"):
                page.frames[1].wait_for_load_state()
                return
            page.wait_for_timeout(100)
        raise AssertionError("the frame did not load")

    s.call(framed)
    return tools["browser_read"].run({})


@pytest.mark.browser
def test_typing_into_another_sites_frame_is_judged_by_that_site(kit, local_site: str) -> None:
    """A field in a frame belongs to the frame's site: the grant and the private mark follow
    it, not the top page's (review, 2026-12-05)."""
    s, tools, sites = kit
    page = _open_with_frame(s, tools, local_site)
    typing = tools["browser_type"]
    inner, outer = {"n": _n(page, "Message"), "text": "x"}, {"n": _n(page, "Name"), "text": "x"}
    assert typing.sends_to(inner) == "site:localhost"
    assert typing.sends_to(outer) == "site:127.0.0.1"
    assert not tools["browser_read"].private({})
    sites.append("localhost")  # the frame is one of the user's sites
    assert tools["browser_read"].private({})


@pytest.mark.browser
def test_a_payment_providers_frame_makes_the_page_a_payment_page(
    kit, local_site: str, monkeypatch
) -> None:
    from spa_core.policy import danger

    s, tools, _ = kit
    page = _open_with_frame(s, tools, local_site)
    go = {"n": _n(page, "Continue")}
    assert not tools["browser_click"].pays(go)
    monkeypatch.setattr(danger, "PAYMENT_HOSTS", ("localhost",))
    assert tools["browser_click"].pays(go)


@pytest.mark.browser
def test_a_number_from_an_old_page_is_refused(kit, local_site: str) -> None:
    from spa_core.tools.base import ToolFailed

    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    send = _n(page, "Send")
    tools["browser_open"].run({"url": f"{local_site}/next.html"})
    with pytest.raises(ToolFailed, match="Read the page again"):
        tools["browser_click"].run({"n": send})
