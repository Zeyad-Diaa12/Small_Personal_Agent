"""Hiding the user's saved details in everything SPA's browser says (ADR-0077)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote, quote_plus

import pytest
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.integrations.browser.veil import Veil
from spa_core.storage.web_profile import WebProfile

SITE = "https://forms.example.org/join"
OTHER = "https://news.example.com/"
SAVED = {
    "full_name": "Alex Marie Doe",
    "given_name": "Ali",
    "email": "alex.doe@example.org",
    "phone": "+1 555 010 0199",
    "street": '12 "Old Mill" Example Street, Building 7, Second Entrance, North Side',
    "city": "Riverton",
    "birthday": "1990-04-07",
}
ANSWERS = {"Dietary needs": "No nuts please", "T-shirt": "XL"}


def _el(n: int, role: str, name: str, value: str = "", **more: Any) -> Element:
    token = more.pop("mark", "")  # the number SPA put on it
    return Element(n, role, name, value, more.pop("frame", ""), "", token=token, **more)


def _veil(details: dict[str, str] | None = None) -> Veil:
    profile = WebProfile(SAVED if details is None else details, ANSWERS, "r1")
    return Veil(lambda: profile)


def _filled(*details: str, own: tuple[str, ...] = ()) -> Veil:
    veil = _veil()
    for i, detail in enumerate(details):
        veil.filling(f"e:{i + 1}", detail, SAVED[detail], SITE)
    for i, label in enumerate(own):
        veil.filling(f"e:{i + 50}", label, ANSWERS[label], SITE)
    return veil


def test_without_a_profile_nothing_changes() -> None:
    veil = Veil(lambda: WebProfile({}, {}, "r0"))
    view = PageView("e", SITE, "Join", [_el(1, "textbox", "Email", value="a@b.example")], "Hi")
    assert not veil.on
    assert veil.hide("Write to a@b.example", SITE) == "Write to a@b.example"
    assert veil.view(view) is view


@pytest.mark.parametrize(
    "said",
    [
        "Signed in as alex.doe@example.org",
        "ALEX.DOE@Example.ORG",
        "alex.doe @ example.org",
        "al\u200bex.d\u00adoe@example.org",
        f"https://x.example/?q={quote('alex.doe@example.org', safe='')}",
        f"https://x.example/?q={quote(quote('alex.doe@example.org', safe=''), safe='')}",
        "/u/%61lex.doe%40example.org/start",
    ],
)
def test_the_email_is_hidden_anywhere_even_before_it_was_filled(said: str) -> None:
    out = _veil().hide(said, OTHER)
    assert "(your email)" in out
    assert "doe" not in out.casefold()


@pytest.mark.parametrize(
    "said",
    [
        "+1 555 010 0199", "15550100199", "(555) 010-0199", "555.010.0199", "001 555 0100199",
        "0555 010 0199", "010-0199", "+1%20555%20010%200199", "%2B15550100199", "٥٥٥٠١٠٠١٩٩",
        "555\u00a0010\u2011 0199",
    ],
)  # fmt: skip
def test_the_phone_is_hidden_however_it_is_grouped(said: str) -> None:
    out = _veil().hide(f"Call {said} now", OTHER)
    assert "(your phone)" in out
    assert "0199" not in out and "٠١٩٩" not in out


def test_a_space_in_an_address_stays_whole() -> None:
    assert _veil().hide("/?w=Hi%20+1%20555%20010%200199", OTHER) == "/?w=Hi%20(your phone)"


def test_a_number_beside_the_phone_does_not_save_it() -> None:
    assert "0199" not in _veil().hide("Table 4 555 010 0199 12 guests", OTHER)
    assert _veil().hide("Order 7730021456", OTHER) == "Order 7730021456"


@pytest.mark.parametrize(
    "said",
    [
        SAVED["street"], SAVED["street"].upper(), SAVED["street"].replace(",", "\n"),
        SAVED["street"].replace(" ", "   "), quote_plus(SAVED["street"]), quote(SAVED["street"]),
        repr(SAVED["street"].replace(",", "\n")), SAVED["street"].replace('"', '\\"'),
    ],
)  # fmt: skip
def test_the_street_is_hidden_with_quotes_line_breaks_and_encoding(said: str) -> None:
    out = _veil().hide(f"Send to: {said}!", OTHER)
    assert "(your street)" in out
    assert "mill" not in out.casefold() and "north" not in out.casefold()


@pytest.mark.parametrize("length", [10, 16, 40, 60])
def test_a_value_cut_short_is_hidden_too(length: int) -> None:
    cut = SAVED["street"].replace('"', "'")[:length]
    for text in (f'button "Send to {SAVED["street"][:length]}"', SAVED["street"][:length]):
        assert "(your street)" in _veil().hide(text, OTHER), (cut, text)
    assert "alex.doe" not in _veil().hide("Reply to alex.doe@exam", OTHER)


def test_other_details_are_hidden_once_filled() -> None:
    assert "Alex Marie Doe" in _veil().hide("Hello Alex Marie Doe", SITE)
    veil = _filled("full_name", "birthday", own=("Dietary needs",))
    out = veil.hide("Hello alex  marie doe, born 07/04/1990 or 4/7/1990. No nuts please!", OTHER)
    assert out == (
        "Hello (your full name), born (your birthday) or (your birthday). (your Dietary needs)!"
    )


def test_a_plain_word_is_hidden_only_on_the_site_that_got_it() -> None:
    veil = Veil(lambda: WebProfile({}, {"Club": "Riverside"}, "r"))
    veil.filling("e:1", "Club", "Riverside", SITE)
    assert veil.hide("Shops in RIVERSIDE", SITE) == "Shops in (your Club)"
    assert veil.hide("Riversiders", SITE) == "Riversiders"
    assert veil.hide("/?place=Riverside&x=1", SITE) == "/?place=(your Club)&x=1"
    assert veil.hide("/?q=Shops%20Riverside%20centre", SITE) == "/?q=Shops%20(your Club)%20centre"
    assert veil.hide("Shops in Riverside", OTHER) == "Shops in Riverside"
    # Where the text comes from is not known: hidden.
    assert veil.hide("Shops in Riverside") == "Shops in (your Club)"
    assert veil.hide("Shops in Riverside", "about:blank") == "Shops in (your Club)"


COMMON = {
    "given_name": "Alexandra", "family_name": "Example", "city": "Riverton", "region": "Northland",
    "country": "Egypt", "company": "Example Works", "job_title": "Engineer",
}  # fmt: skip


@pytest.mark.parametrize("detail", COMMON)
def test_a_common_word_is_hidden_only_as_what_a_field_holds(detail: str) -> None:
    word = COMMON[detail]
    veil = Veil(lambda: WebProfile(COMMON, {}, "r"))
    veil.filling("e:1", detail, word, SITE)
    name = detail.replace("_", " ")
    said = f"{word} and others"
    view = veil.view(
        _view(
            _el(1, "textbox", "First", value=word, mark="e:1"),
            _el(2, "textbox", "Again", value=word.upper(), mark="e:2", near=word),
            _el(3, "link", word, match=said, mark="e:3"),
            _el(4, "textbox", "Notes", value=said, mark="e:4"),
            _el(5, "textbox", word, value=word, mark="e:1"),  # named by what it holds
            title=word,
            text=said,
        )
    )
    assert [e.value for e in view.elements] == [f"(your {name})"] * 2 + ["", said, f"(your {name})"]
    assert [e.name for e in view.elements] == ["First", "Again", word, "Notes", f"(your {name})"]
    assert view.title == word and view.text == said and view.elements[2].match == said
    assert veil.hide(said, SITE) == said and veil.hide(f"/?a={word}", SITE) == f"/?a={word}"
    printed = f'[2] Edit "{word}" [value="{word}" actions=[set_value]]'
    assert veil.hide(printed) == f'[2] Edit "{word}" [value="(your {name})" actions=[set_value]]'
    # A picture would show the field.
    page = {"title": word, "text": said, "values": [], "tokens": {}}
    assert not veil.shows(page, SITE) and veil.shows({**page, "values": [word]}, SITE)


def test_a_short_value_stays_in_running_text_but_not_in_an_address() -> None:
    veil = _filled(own=("T-shirt",))
    assert veil.hide("Size XL, XLIX", SITE) == "Size XL, XLIX"
    out = veil.hide("https://forms.example.org/?size=XL#done", SITE)
    assert out == "https://forms.example.org/?size=(your T-shirt)#done"


def test_hiding_twice_changes_nothing_more() -> None:
    profile = WebProfile({"full_name": "Your Email"}, {"Club": "Name"}, "r")
    veil = Veil(lambda: profile)
    veil.filling("e:1", "full_name", "Your Email", SITE)
    veil.filling("e:2", "Club", "Name", SITE)
    once = veil.hide("Your Email in Name", SITE)
    assert once == "(your full name) in (your Club)"
    assert veil.hide(once, SITE) == once


def _view(*elements: Element, **more: Any) -> PageView:
    return PageView("e", SITE, more.pop("title", "Join"), list(elements), more.pop("text", ""))


def test_a_filled_field_reads_as_the_name_of_what_it_holds() -> None:
    veil = _filled("given_name", "phone")
    view = veil.view(
        _view(
            _el(1, "textbox", "First name", value="Ali", mark="e:1"),
            _el(2, "textbox", "Phone", value="555-0100 (199)", mark="e:2"),
            _el(3, "textbox", "Nickname", value="ALI", mark="e:3"),
            _el(4, "textbox", "Notes", value="Ali was here", mark="e:4"),
        )
    )
    lines = [reader.line(e) for e in view.elements]
    assert lines[0] == '[1] textbox "First name" = (your given name)'
    assert lines[1] == '[2] textbox "Phone" = (your phone)'
    assert lines[2] == '[3] textbox "Nickname" = (your given name)'  # a copy of it
    assert lines[3].endswith("= Ali was here")
    assert view.element(1) is view.elements[0]


def test_an_emptied_field_and_the_models_own_text_read_as_they_are() -> None:
    veil = _filled("given_name")
    empty = _view(_el(1, "textbox", "First name", value="", mark="e:1"))
    assert veil.view(empty).elements[0].value == ""
    veil.typed("e:1", "Sam")
    mine = _view(_el(1, "textbox", "First name", value="Sam", mark="e:1"))
    assert veil.view(mine).elements[0].value == "Sam"
    changed = _view(_el(1, "textbox", "First name", value="Al", mark="e:1"))
    assert veil.view(changed).elements[0].value == "(your given name)"


def test_every_text_of_an_element_and_the_page_is_hidden() -> None:
    mail = SAVED["email"]
    el = _el(
        1, "button", f"Send to {mail}", value=mail, frame=mail, submit=mail, near=mail, match=mail,
        error=f"{mail} is taken", mark="e:9",
    )  # fmt: skip
    raw = _view(el, title=f"Hi {mail}", text=f"Line\n{mail}")
    view = _veil().view(raw)
    assert mail not in reader.format_view(view)
    assert mail not in reader.format_view(view, since=_view())
    shown = view.elements[0]
    assert mail not in repr(shown) and mail not in repr(view)
    # Finding and judging the control still use what the page really says.
    assert reader.as_read(shown) is el
    assert raw.elements[0] is el and raw.title == f"Hi {mail}"


def test_whether_a_page_shows_a_detail() -> None:
    veil = _filled("given_name")
    quiet = {"title": "Join", "text": "Alignment", "values": ["Al"], "tokens": {"e:7": "x"}}
    assert not veil.shows(quiet, SITE)
    assert veil.shows({**quiet, "tokens": {"e:1": "Ali"}}, SITE)
    assert not veil.shows({**quiet, "tokens": {"e:1": ""}}, SITE)
    assert veil.shows({**quiet, "values": ["ali"]}, SITE)
    assert veil.shows({**quiet, "text": SAVED["phone"]}, OTHER)
    assert veil.shows({**quiet, "title": SAVED["email"]}, OTHER)
    assert veil.shows(quiet, f"{OTHER}?m=alex.doe%40example.org")


def test_what_was_filled_stays_hidden_after_the_profile_is_cleared() -> None:
    now = [WebProfile(SAVED, {}, "r1")]
    veil = Veil(lambda: now[0])
    veil.filling("e:1", "email", SAVED["email"], SITE)
    now[0] = WebProfile({}, {}, "r2")
    assert veil.on
    assert "alex" not in veil.hide(SAVED["email"], OTHER)
    assert SAVED["phone"] in veil.hide(SAVED["phone"], OTHER)


def test_no_value_in_its_repr() -> None:
    veil = _filled("email", "city")
    assert "alex" not in repr(vars(veil)) and "Riverton" not in repr(vars(veil))


# ---- a page can't make it slow ------------------------------------------------------------------
_LONG = 200_000
# What a user may well have saved, with the marks the patterns treat in a special way.
_ODD = {
    "Languages": "C + + Java", "Handle": "@alexdoe", "Role": "Lead @ Example Works, North",
    "Motto": '"Slow" . . . and \\ steady', "Weight": "+ 5 kg", "Dots": ". . . .",
    "Twos": "2 2 2 2 2",
    "Page": "https://example.org/a, b/?x=%20&y=1",
}  # fmt: skip
_RUNS = {
    "open": "(", "plus": "+", "zero": "0", "dash": "-", "space": " ", "coded percent": "%25",
    "equals": "=", "value": '="', "unseen": "\u200b", "plus open": "+(", "zero open": "0(",
    "open space": "( ", "digits": "1 ", "ones": "1", "slash": "\\", "quote": '\\"', "dot": ".",
    "coded space": "%20", "coded twice": "%2520", "percent": "%", "at": "@", "at space": "@ ",
    "comma": ", ", "nbsp": "\u00a0", "unseen space": "\u200b ", "nines": "99 ", "marks": "\ufdd0",
}  # fmt: skip
_AFTER = {  # a start that fits, and then the same thing for ever
    "email": "alex.doe", "email at": "alex.doe@", "name": "alex", "street": "12", "phone": "+1 555",
    "phone middle": "0100", "language": "=C", "role": "Lead", "motto": "Slow", "birthday": "1990",
}  # fmt: skip


def _everything() -> Veil:
    saved = {
        **SAVED, "family_name": "Doe", "company": "Example Works", "job_title": "Archivist",
        "website": "https://alex.example.org", "address_line2": "Floor 2 - Door 22",
        "postcode": "90210", "region": "North", "country": "Egypt",
    }  # fmt: skip
    answers = {**ANSWERS, **_ODD}
    veil = Veil(lambda: WebProfile(saved, answers, "r1"))
    for i, (name, value) in enumerate([*saved.items(), *answers.items()]):
        veil.filling(f"e:{i}", name, value, SITE)
    return veil


def _seconds(veil: Veil, text: str) -> float:
    """Of this thread's own work, so a busy computer makes no difference."""
    start = time.thread_time()
    veil.hide(text)
    return time.thread_time() - start


def _is_quick(veil: Veil, unit: str, start: str = "", size: int = _LONG) -> None:
    text = start + unit * (size // len(unit))
    took = _seconds(veil, text)
    assert took < 5  # generous: a slow machine is no failure, and the next line compares
    # In proportion to the text; very short times say nothing.
    assert _seconds(veil, start + unit * (2 * size // len(unit))) < 3 * max(took, 0.1)


@pytest.mark.parametrize("unit", _RUNS.values(), ids=_RUNS.keys())
def test_a_long_run_of_one_mark_is_searched_quickly(unit: str) -> None:
    _is_quick(_everything(), unit)


@pytest.mark.parametrize("start", _AFTER.values(), ids=_AFTER.keys())
def test_a_long_run_after_a_start_that_fits_is_searched_quickly(start: str) -> None:
    veil = _everything()
    for unit in ("(", "+", " ", ".", "0", "-", "\u200b", "%25", "%20", "\\", " .", "+ "):
        _is_quick(veil, unit, start, _LONG // 8)


@pytest.mark.parametrize("detail", ["email", "street", "phone", "full_name", "birthday"])
def test_the_first_half_of_a_detail_over_and_over_is_searched_quickly(detail: str) -> None:
    half = SAVED[detail][: len(SAVED[detail]) // 2]
    veil = _everything()
    _is_quick(veil, half)
    _is_quick(veil, half + " ")


def test_a_million_marks_take_in_proportion() -> None:
    veil = _everything()
    assert _seconds(veil, "(" * 1_000_000) < 8 * max(_seconds(veil, "(" * _LONG), 0.1)


@pytest.mark.parametrize("value", [*_ODD.values(), "a.b @ c", "...", "+"])
def test_a_value_with_odd_marks_is_hidden_and_hides_nothing_else(value: str) -> None:
    veil = Veil(lambda: WebProfile({}, {"Note": value}, "r"))
    veil.filling("e:1", "Note", value, SITE)
    assert veil.whole(value, SITE) == "(your Note)"
    assert veil.hide(f"/?a={quote_plus(value)}&b=2", SITE) == "/?a=(your Note)&b=2"
    assert (
        veil.hide("Nothing of it, here (1) or there.", SITE) == "Nothing of it, here (1) or there."
    )
