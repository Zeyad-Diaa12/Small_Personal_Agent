"""SPA's browser tools (ADR-0040 §3)."""

from __future__ import annotations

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
        "browser_fill",
    }  # fmt: skip
    core = {n for n, t in names.items() if not t.deferred}
    assert core == {
        "browser_open", "browser_read", "browser_click", "browser_type", "browser_fill",
    }  # fmt: skip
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
    with pytest.raises(ToolFailed, match=r"its label now reads .Delete everything.") as failed:
        tools["browser_click"].run({"n": arch})
    # The fresh read lists it under its new label, judged again on the next call.
    assert _n(str(failed.value), "Delete everything") == arch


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
    assert pick.prepare({"n": actions, "option": "Delete selected"})["_commit"] == "delete"
    with pytest.raises(ToolFailed, match="unambiguous"):
        pick.run({"n": actions, "option": "Missing"})
    pick.run({"n": actions, "option": "Choose"})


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
    assert "_commit" not in typing.prepare({"n": repo, "text": "spa"})
    enter = typing.prepare({"n": repo, "text": "spa", "submit": True})
    assert enter["_commit"] == "delete" and enter["_site"] == "site:127.0.0.1"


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
def test_a_download_during_a_task_is_saved_and_audited(
    tmp_path: Path, local_site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spa_core.tools.builtin import browser as browser_module

    # No settle time: the download event comes after the click returned, as on a slow runner.
    monkeypatch.setattr(browser_module, "SETTLE_MS", 0)
    s, tools, folder, got = _download_kit(tmp_path, [str(tmp_path)])
    try:
        page = tools["browser_open"].run({"url": f"{local_site}/download.html"})
        # The click waits for the download it started, even when the event comes after the
        # page settled (a slow Windows CI runner, 2026-12-05): saved and told in one step.
        out = tools["browser_click"].run({"n": _n(page, "Get the file")})
        assert (folder / "file.txt").read_text() == "hello\n"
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
    from spa_core.shared import page_signals

    s, tools, _ = kit
    page = _open_with_frame(s, tools, local_site)
    go = {"n": _n(page, "Continue")}
    assert not tools["browser_click"].pays(go)
    monkeypatch.setattr(page_signals, "PAYMENT_HOSTS", ("localhost",))
    assert tools["browser_click"].pays(go)


@pytest.mark.browser
def test_a_number_from_an_old_page_is_refused(kit, local_site: str) -> None:
    from spa_core.tools.base import ToolFailed

    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    send = _n(page, "Send")
    tools["browser_open"].run({"url": f"{local_site}/next.html"})
    with pytest.raises(ToolFailed, match="not on the page now") as failed:
        tools["browser_click"].run({"n": send})
    assert _n(str(failed.value), "Back home") != send


@pytest.mark.browser
def test_a_read_by_a_fields_html_name_finds_it(kit, local_site: str) -> None:
    """A small model asked for the box by its HTML name and saw nothing (v0.2.0 report)."""
    _, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/search.html"})
    out = tools["browser_read"].run({"query": "search_query"})
    assert '"Search"' in out and "Nothing matched" not in out
    assert "search_query" not in out.split("Elements:", 1)[1].split("Text:", 1)[0]


@pytest.mark.browser
def test_a_read_that_matches_nothing_shows_the_whole_page(kit, local_site: str) -> None:
    _, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/search.html"})
    out = tools["browser_read"].run({"query": "weather forecast"})
    assert 'Nothing matched "weather forecast"; here is the whole page.' in out
    assert '"Show other picks"' in out and '"Search"' in out


@pytest.mark.browser
def test_a_stale_number_comes_back_with_fresh_numbers(kit, local_site: str) -> None:
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/search.html"})
    old = _n(page, "River song 1")
    tools["browser_click"].run({"n": _n(page, "Show other picks")})
    with pytest.raises(ToolFailed) as failed:
        tools["browser_click"].run({"n": old})
    said = str(failed.value)
    first = said.splitlines()[0]
    assert f"[{old}]" not in first  # the same mistake reads the same, so the guard counts it
    assert "Use one of these numbers" in said
    fresh = _n(said, "River song 2")
    assert fresh != old
    tools["browser_click"].run({"n": fresh})


@pytest.mark.browser
def test_a_number_that_was_never_on_the_page_lists_the_page(kit, local_site: str) -> None:
    _, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/search.html"})
    with pytest.raises(ToolFailed) as failed:
        tools["browser_type"].run({"n": 999, "text": "hello"})
    said = str(failed.value)
    assert "[999]" not in said.splitlines()[0]
    assert "Use one of these numbers" in said and '"Search"' in said


@pytest.mark.browser
def test_a_sign_in_is_left_to_the_user_from_its_first_field(kit, local_site: str) -> None:
    """Some sites ask for the email first and refuse a window that software controls on that
    step (v0.2.0 report): SPA stops at the first sign-in field and offers a normal window."""
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/signin.html"})
    assert '"Email or phone" (signin field: the user fills this in)' in page
    assert '"Code from your phone" (signin field: the user fills this in)' in page
    assert '"Newsletter email" (' not in page  # an ordinary email field is not a sign-in
    with pytest.raises(NeedsUser, match="normal window") as need:
        tools["browser_type"].run({"n": _n(page, "Email or phone"), "text": "me@example.org"})
    assert need.value.action == "sign_in_window"
    assert need.value.url == f"{local_site}/signin.html"


@pytest.mark.browser
def test_a_sign_in_code_in_the_address_is_hidden(kit, local_site: str) -> None:
    """A sign-in that comes back with a code or token in the address never shows it to the
    model, the events or the audit log (ADR-0050); the browser keeps the real address."""
    s, tools, _ = kit
    out = tools["browser_open"].run({"url": f"{local_site}/next.html?code=SECRET1&lang=en"})
    tools["browser_tabs"].run({"action": "new"})
    listed = tools["browser_tabs"].run({"action": "list"})
    assert "SECRET1" not in out and "SECRET1" not in listed
    assert f'url="{local_site}/next.html?code=•••&lang=en"' in out
    assert s.call(lambda ctx: ctx.pages[0].url).endswith("code=SECRET1&lang=en")


@pytest.mark.browser
def test_a_page_built_after_it_loads_is_read_once_it_has_elements(kit, local_site: str) -> None:
    """A site that builds its page by script showed "no elements" on open, and the text of an
    invisible frame ("Error 401") made a small model think the address was wrong (v0.2.0 run)."""
    _, tools, _ = kit
    out = tools["browser_open"].run({"url": f"{local_site}/late.html"})
    assert '"Start watching"' in out
    # The frame's own words, not a bare "401": the test server's random port can contain it.
    assert "Error 401" not in out and "That is an error" not in out
    assert "hidden helper" not in out


@pytest.mark.browser
def test_a_covered_element_names_what_covers_it(kit, local_site: str) -> None:
    """In a real run a small model clicked a site's search buttons while a suggestion list and
    a promo dialog lay on top of them. Told only "something covers it", it tried other numbers
    (2026-12-07). The error now names what is on top and lists that box's own controls."""
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/suggest.html"})
    with pytest.raises(ToolFailed) as failed:
        tools["browser_click"].run({"n": _n(page, "Go")})
    said = str(failed.value)
    assert said.splitlines()[0].startswith("Error: the element did not take the action")
    assert "list" in said and f'[{_n(page, "octopus")}] option "octopus"' in said
    assert f'[{_n(page, "octave")}] option "octave"' in said and "Feeling lucky" not in said

    with pytest.raises(ToolFailed) as failed:
        tools["browser_click"].run({"n": _n(page, "Feeling lucky")})
    said = str(failed.value)
    assert 'On top of it: a dialog "Try our app", with:' in said
    assert f'[{_n(page, "No thanks")}] button "No thanks"' in said
    assert "<web_page" in said  # the page's words stay marked as data

    # Closing the dialog with its own button frees the element.
    tools["browser_click"].run({"n": _n(page, "No thanks")})
    assert "lucky" in tools["browser_click"].run({"n": _n(page, "Feeling lucky")})


@pytest.mark.browser
def test_a_covered_element_fails_fast_and_says_why(kit, local_site: str) -> None:
    import time

    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/covered.html"})
    started = time.monotonic()
    with pytest.raises(ToolFailed) as failed:
        tools["browser_click"].run({"n": _n(page, "Open menu")})
    said = str(failed.value)
    assert time.monotonic() - started < 12
    assert "covers it" in said and "outside the page" not in said
    assert "timeout" not in said.splitlines()[0].lower()  # not taken for a site refusing SPA


@pytest.mark.browser
def test_a_whole_form_is_one_step_and_its_button_stays_a_step_of_its_own(
    kit, local_site: str
) -> None:
    """ADR-0069: one step per field made a short form a long task."""
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/booking.html"})
    assert 'button "Reserve" (disabled)' in page  # what the page waits for is shown
    book = {"n": _n(page, "Reserve")}
    with pytest.raises(ToolFailed, match="disabled, so nothing was pressed"):
        tools["browser_click"].run(book)
    fill = tools["browser_fill"]
    fields = {"Guest": "Alex Doe", "City": "oslo", "Room": "maple", "Quiet floor": "yes"}
    out = fill.run({"fields": fields})
    assert "4 of 4" in out and "City: filled (chose 'Oslo')" in out
    assert "changed: [" in out and 'button "Reserve"\n' in out + "\n"
    assert "Reserved" not in out.split("Filled in", 1)[1]
    assert "Reserved Alex Doe Oslo Maple true" in tools["browser_click"].run(book)
    assert fill.sends({}) and fill.sends_to({"fields": fields}) == "site:127.0.0.1"
    assert "City: oslo" in fill.typed({"fields": fields})


@pytest.mark.browser
def test_a_fill_stops_where_it_is_not_certain_and_says_what_is_done(kit, local_site: str) -> None:
    s, tools, _ = kit
    tools["browser_open"].run({"url": f"{local_site}/booking.html"})
    fill = tools["browser_fill"]

    def value(of: str) -> str:
        return s.call(lambda ctx: s.page().evaluate(f"document.getElementById('{of}').value"))

    with pytest.raises(ToolFailed) as stopped:
        fill.run({"fields": {"Guest": "Alex Doe", "City": "Os", "Room": "Maple"}})
    said = str(stopped.value)
    assert "- Guest: filled" in said
    assert "- City: refused" in said and "Osaka" in said and "Ostrava" in said
    assert "does not count" in said
    assert "- Room: filled" in said and value("room") == "Maple"
    assert "do not repeat these:\n- Guest" in said and "- Room" in said
    with pytest.raises(ToolFailed, match=r"does not offer 'Birch'\. It offers: None, Maple"):
        fill.run({"fields": {"Room": "Birch"}})
    # A wrong name reports not found for that field while filling the others.
    with pytest.raises(ToolFailed) as missing:
        fill.run({"fields": {"Guest": "Other", "Phone": "1"}})
    assert "- Guest: filled" in str(missing.value)
    assert "- Phone: not found" in str(missing.value)
    # A field for the user: nothing at all is typed.
    with pytest.raises(NeedsUser, match="password"):
        fill.run({"fields": {"Guest": "Alex Doe", "Password": "x"}})
    assert value("guest") == "Other"


@pytest.mark.browser
def test_enter_never_sends_a_form_that_has_more_fields(kit, local_site: str) -> None:
    """A model pressed Enter in the subject and sent a message without its text (2026-12-12)."""
    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    email = {"n": _n(page, "Email"), "text": "a@b.test", "submit": True}
    out = tools["browser_type"].run(email)
    assert "Enter was not pressed" in out and "Message" in out and "a@b.test" in out
    assert "one browser_fill" not in out  # one field is left: nothing to gain
    booking = tools["browser_open"].run({"url": f"{local_site}/booking.html"})
    assert "browser_fill" not in booking
    assert "Thanks, we got it." not in out


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"fields": None},
        {"fields": {}},
        {"fields": "City: Oslo"},
        {"fields": {"": "Oslo"}},
        {"fields": {"City": ["Oslo"]}},
        {"fields": {"City": {"nested": 1}}},
    ],
)
def test_browser_fill_policy_helpers_never_raise_on_unusable_fields(args: dict) -> None:
    """Empty or malformed fields fail at run time, never inside policy decide()."""
    from spa_core.policy.engine import decide
    from spa_core.policy.grants import Grants

    tools = {t.name: t for t in browser_tools(BrowserSession(Path("unused")), list, list)}
    fill = tools["browser_fill"]
    assert fill.typed(args) == ""
    assert fill.sends(args) is True
    assert fill.sends_off(args) is True
    assert fill.pays(args) is False
    assert fill.commits(args) is None
    decision = decide(
        fill,
        args,
        allowed_folders=[],
        overrides={},
        grants=Grants(),
        mode="auto",
        tainted=True,
        private=True,
    )
    assert decision.action == "ask"
    with pytest.raises(ToolFailed):
        fill.run(args)


def test_browser_open_and_element_policy_helpers_handle_malformed_input() -> None:
    """Malformed URLs and non-finite element numbers never raise inside policy helpers."""
    from spa_core.integrations.browser import reader
    from spa_core.tools.builtin.browser.runner import BrowserRunner

    session = BrowserSession(Path("unused"))
    tools = {t.name: t for t in browser_tools(session, list, list)}
    bad_open = {"url": "http://[bad"}
    assert tools["browser_open"].sends_to(bad_open) is None
    assert tools["browser_open"].private(bad_open) is False

    runner = BrowserRunner(session, list, list, lambda: Path("unused"), lambda e: None)
    runner.current = reader.PageView(
        url="https://example.org/form",
        title="Form",
        text="",
        elements=[reader.Element(1, "textbox", "City", "t1", "", "")],
        frame_urls=[],
        payment_fields=False,
        epoch="1",
        next_n=2,
    )
    assert runner.element(float("inf")) is None
    assert runner.click_kind({"n": float("inf")}) is None
