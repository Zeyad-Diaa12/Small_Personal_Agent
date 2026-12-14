"""Reading a page as numbered elements (ADR-0040 §4)."""

from __future__ import annotations

import pytest
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView, StaleRead
from spa_core.integrations.browser.session import BrowserSession


def _read(session: BrowserSession, url: str | None = None, since: PageView | None = None):
    def go(ctx: object) -> PageView:
        if url:
            session.page().goto(url)
        return reader.read(session.page(), since=since)

    return session.call(go)


def _names(view: PageView) -> list[str]:
    return [e.name for e in view.elements]


@pytest.mark.browser
def test_form_fields_are_numbered_with_names(session: BrowserSession, local_site: str) -> None:
    view = _read(session, f"{local_site}/form.html")
    assert view.title == "Contact"
    for name in ("Email", "Message", "Send", "Topic", "Next page"):
        assert name in _names(view), name
    assert [e.n for e in view.elements] == list(range(1, len(view.elements) + 1))
    assert "We answer within a day." in view.text


@pytest.mark.browser
def test_hidden_elements_are_left_out(session: BrowserSession, local_site: str) -> None:
    assert "Hidden button" not in _names(_read(session, f"{local_site}/form.html"))


@pytest.mark.browser
def test_elements_inside_frames_and_shadow_roots_are_found(
    session: BrowserSession, local_site: str
) -> None:
    session.call(lambda ctx: session.page().goto(f"{local_site}/frames.html"))
    session.call(lambda ctx: session.page().wait_for_timeout(300))
    names = _names(_read(session))
    assert "Shadow button" in names and "Inside frame" in names


@pytest.mark.browser
def test_password_and_card_fields_are_marked(session: BrowserSession, local_site: str) -> None:
    view = _read(session, f"{local_site}/form.html")
    kinds = {e.name: e.kind for e in view.elements}
    assert (kinds["Password"], kinds["Card number"]) == ("password", "card")  # field kinds
    assert view.payment_fields


@pytest.mark.browser
def test_numbers_stay_while_the_page_stays(session: BrowserSession, local_site: str) -> None:
    first = _read(session, f"{local_site}/form.html")
    again = _read(session, since=first)
    assert [(e.n, e.name) for e in again.elements] == [(e.n, e.name) for e in first.elements]


@pytest.mark.browser
def test_a_stale_number_is_refused(session: BrowserSession, local_site: str) -> None:
    first = _read(session, f"{local_site}/form.html")
    send = next(e.n for e in first.elements if e.name == "Send")
    after = _read(session, f"{local_site}/next.html", since=first)
    assert min(e.n for e in after.elements) > max(e.n for e in first.elements)  # never reused
    with pytest.raises(StaleRead):
        session.call(lambda ctx: reader.locate(session.page(), after, send))
    with pytest.raises(StaleRead):  # the old read's element is gone from the page
        session.call(lambda ctx: reader.locate(session.page(), first, send))


@pytest.mark.browser
def test_locate_finds_the_element(session: BrowserSession, local_site: str) -> None:
    view = _read(session, f"{local_site}/form.html")
    send = next(e.n for e in view.elements if e.name == "Send")
    text = session.call(lambda ctx: reader.locate(session.page(), view, send).inner_text())
    assert text == "Send"


def _el(n: int, name: str, value: str = "") -> Element:
    return Element(n=n, role="button", name=name, value=value, frame="", kind="")


def test_format_view_lists_elements_and_text() -> None:
    view = PageView("e1", "https://x.test/", "X", [_el(1, "Send")], "Hello there.", 2)
    out = reader.format_view(view)
    assert '[1] button "Send"' in out and "Hello there." in out and "https://x.test/" in out


def test_format_view_shows_what_changed() -> None:
    old = PageView("e1", "https://x.test/", "X", [_el(1, "Send"), _el(2, "Old")], "a", 3)
    new = PageView("e1", "https://x.test/", "X", [_el(1, "Send", "on"), _el(3, "Thanks")], "a", 4)
    out = reader.format_view(new, since=old)
    assert 'added: [3] button "Thanks"' in out
    assert 'gone: [2] button "Old"' in out
    assert 'changed: [1] button "Send" = on' in out


def test_format_view_says_when_nothing_changed() -> None:
    view = PageView("e1", "https://x.test/", "X", [_el(1, "Send")], "a", 2)
    assert "Nothing changed on the page" in reader.format_view(view, since=view)


@pytest.mark.browser
def test_the_fallback_reads_the_accessibility_snapshot(
    session: BrowserSession, local_site: str, monkeypatch
) -> None:
    monkeypatch.setattr(reader, "SCRIPT", "() => { throw new Error('broken page'); }")
    view = _read(session, f"{local_site}/form.html")
    assert "Send" in _names(view)


BROKEN = "() => { throw new Error('broken page'); }"


@pytest.mark.browser
def test_the_fallback_finds_the_right_one_of_two_same_named_buttons(
    session: BrowserSession, local_site: str, monkeypatch
) -> None:
    """The fallback used to click the first "Delete" whichever was meant (review,
    2026-12-05); "Delete account" must not count as one of them either."""
    monkeypatch.setattr(reader, "SCRIPT", BROKEN)
    view = _read(session, f"{local_site}/twins.html")
    second = [e for e in view.elements if e.name == "Delete"][1]
    session.call(lambda ctx: reader.locate(session.page(), view, second.n).click())
    assert session.call(lambda ctx: session.page().title()) == "second"


@pytest.mark.browser
def test_the_fallback_refuses_when_the_same_named_buttons_changed(
    session: BrowserSession, local_site: str, monkeypatch
) -> None:
    monkeypatch.setattr(reader, "SCRIPT", BROKEN)
    view = _read(session, f"{local_site}/twins.html")
    second = [e for e in view.elements if e.name == "Delete"][1]
    session.call(
        lambda ctx: session.page().evaluate(
            "document.body.insertAdjacentHTML('afterbegin', '<button>Delete</button>')"
        )
    )
    with pytest.raises(StaleRead):
        session.call(lambda ctx: reader.locate(session.page(), view, second.n))


@pytest.mark.browser
def test_the_fallback_marks_password_fields(
    session: BrowserSession, local_site: str, monkeypatch
) -> None:
    monkeypatch.setattr(reader, "SCRIPT", BROKEN)
    view = _read(session, f"{local_site}/form.html")
    kinds = {e.name: e.kind for e in view.elements}
    assert (kinds["Password"], kinds["Email"], kinds["Card number"]) == ("password", "", "card")


@pytest.mark.browser
def test_a_link_in_a_row_says_what_the_row_is_about(
    session: BrowserSession, local_site: str
) -> None:
    """Asked to answer one person's message, a model opened the first link of the page: the
    list of links did not say whose each one was (2026-12-12)."""
    view = _read(session, f"{local_site}/rows.html")
    lines = [reader.line(e) for e in view.elements]
    assert [x.split("] ", 1)[1] for x in lines] == [
        'link "New order"',
        'link "Open" (beside: Garden chair 4 May)',
        'link "Open" (beside: Desk lamp 9 May)',
        'button "Remove" (beside: Blue mug)',
    ]
    found = reader.only(view, "lamp")
    assert [e.near for e in found.elements] == ["Desk lamp 9 May"]
