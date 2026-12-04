"""SPA's browser tools (ADR-0040 §3)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import NeedsUser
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


@pytest.mark.browser
def test_page_text_is_wrapped_and_shielded(kit, local_site: str) -> None:
    _, tools, _ = kit
    out = tools["browser_open"].run({"url": f"{local_site}/injection.html"})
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
        assert seen == []  # opened by a task: not the user's site yet
        need.value.on_continue()  # the user signed in and pressed Continue
        assert seen == ["127.0.0.1"]
    finally:
        s.close()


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
    assert opener.sends_to({"url": "https://mail.google.com/x"}) == "site:google.com"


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
def test_a_number_from_an_old_page_is_refused(kit, local_site: str) -> None:
    from spa_core.tools.base import ToolFailed

    _, tools, _ = kit
    page = tools["browser_open"].run({"url": f"{local_site}/form.html"})
    send = _n(page, "Send")
    tools["browser_open"].run({"url": f"{local_site}/next.html"})
    with pytest.raises(ToolFailed, match="Read the page again"):
        tools["browser_click"].run({"n": send})
