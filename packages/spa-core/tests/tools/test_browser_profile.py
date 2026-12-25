"""Filling the user's saved details into real pages, and hiding them afterwards (ADR-0077)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import quote

import pytest
from spa_core.integrations.browser.pictures import browser_shows
from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.browser.veil import Veil
from spa_core.integrations.cua.own_browser import OwnBrowser
from spa_core.storage.web_profile import Cipher, WebProfileStore
from spa_core.tools.base import NeedsUser, Tool, ToolFailed, images_of
from spa_core.tools.builtin import browser
from spa_core.tools.builtin.browser import browser_tools_now

pytestmark = pytest.mark.browser

SAVED = {
    "full_name": "Alex Doe", "email": "alex.doe@example.org", "phone": "+1 555 010 0199",
    "street": "12 Example Street", "city": "Riverton", "postcode": "90210", "country": "Egypt",
    "company": "Example Works", "job_title": "Archivist", "website": "https://alexdoe.example/",
    "birthday": "1990-04-07", "region": "Northshire",
}  # fmt: skip
ANSWERS = {"Dietary needs": "No nuts please"}
SECRET = re.compile(
    r"alex.{0,3}doe|\bdoe\b|555.{0,3}010|0199|12 Example|90210|1990|nuts", re.IGNORECASE
)


# Common words: hidden only as what a field holds, so a page may print them elsewhere.
COMMON = re.compile(r"\balex\b|Riverton|Egypt|Example Works|Archivist|Northshire", re.IGNORECASE)


class Site:
    """Pages on two local ports: two addresses, so also two sites with two answers."""

    def __init__(self) -> None:
        self.pages: dict[str, str] = {}
        self.asked: list[str] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                site.asked.append(self.path)
                body = site.pages.get(self.path.split("?", 1)[0])
                data = (body or "missing").encode()
                self.send_response(200 if body is not None else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self.servers = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        for server in self.servers:
            Thread(target=server.serve_forever, daemon=True).start()
        self.url, self.other = (f"http://127.0.0.1:{s.server_address[1]}" for s in self.servers)

    def close(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()


class Desk:
    """One browser for all tests of this file, and for each test a profile and pages of its own."""

    def __init__(self, session: BrowserSession, folder: Path) -> None:
        self.session, self.site = session, Site()
        self.store = WebProfileStore(folder / "p.bin", Cipher(lambda b: b, lambda b: b))
        self.veil = Veil(self.store.get)
        self.downloads: list[dict[str, Any]] = []
        self.filled: list[dict[str, Any]] = []
        self.said: list[str] = []
        self.folder, self.allowed, self.may_fill = folder, [str(folder)], True
        self.now = browser_tools_now(
            session, list, lambda: self.allowed, self.store, veil=self.veil,
            vision=lambda: True, downloads=lambda: folder,
            on_download=self.downloads.append, on_fill=self.filled.append,
            may_fill=lambda: self.may_fill,
        )  # fmt: skip

    def begin(self) -> None:
        self.site.pages.clear()
        self.store.clear()
        self.store.save(SAVED, ANSWERS)
        self.veil.__init__(self.store.get)  # type: ignore[misc]
        for kept in (self.downloads, self.filled, self.said):
            kept.clear()
        self.allowed, self.may_fill = [str(self.folder)], True
        self.session.task_running = False  # a new task: what the page said before is gone

    def tool(self, name: str) -> Tool:
        return next(t for t in self.now() if t.name == name)

    def do(self, tool: str, **args: Any) -> str:
        """One call as the harness makes it; everything it gives back is kept for the sweep."""
        found = self.tool(tool)
        try:
            ready = found.prepare(dict(args)) if found.prepare else dict(args)
            self.said.append(repr({k: v for k, v in ready.items() if k != "_plan"}))
            out = found.run(ready)
        except Exception as exc:
            self.said.append(f"{exc!r} {exc} {getattr(exc, 'target', '')} {exc.__cause__!r}")
            raise
        self.said.append(out)
        return out

    def open(self, body: str, path: str = "/form") -> str:
        self.site.pages[path] = f"<!doctype html><title>Join</title>{body}"
        return self.do("browser_open", url=self.site.url + path)

    def held(self, css: str) -> str:
        js = "c => { const e = document.querySelector(c); return e.value ?? e.innerText; }"
        return self.session.call(lambda ctx: self.session.page().evaluate(js, css))

    def js(self, script: str) -> Any:
        return self.session.call(lambda ctx: self.session.page().evaluate(script))

    def plan(self, **args: Any) -> dict[str, Any]:
        prepare = self.tool("browser_fill_profile").prepare
        assert prepare is not None
        return prepare(args)

    def fill(self, ready: dict[str, Any]) -> str:
        try:
            out = self.tool("browser_fill_profile").run(ready)
        except Exception as exc:
            self.said.append(f"{exc!r} {exc}")
            raise
        self.said.append(out)
        return out

    def quiet(self, *, printed: bool = False) -> None:
        """No value in anything the model, the log or an error got. ``printed``: the page itself
        writes common words outside its fields, where they stay readable."""
        kept = "\n".join([*self.said, json.dumps([self.filled, self.downloads])])
        for values in (SECRET,) if printed else (SECRET, COMMON):
            found = [kept[max(m.start() - 60, 0) : m.end() + 20] for m in values.finditer(kept)]
            assert not found, found[:4]


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Desk]:
    folder = tmp_path_factory.mktemp("browser")
    session = BrowserSession(folder / "profile", headless=True)
    desk = Desk(session, folder)
    try:
        yield desk
    finally:
        session.close()
        desk.site.close()


@pytest.fixture
def desk(shared: Desk, monkeypatch: pytest.MonkeyPatch) -> Desk:
    monkeypatch.setattr(browser, "SETTLE_MS", 60)  # these pages load nothing
    shared.begin()
    return shared


def _n(page: str, label: str) -> int:
    found = re.search(rf'\[(\d+)\] \w+ "{re.escape(label)}"', page)
    assert found, page
    return int(found[1])


TWELVE = "".join(
    f'<p style="height:220px"><label>{label} <input {more}></label></p>'
    for label, more in (
        ("Full name", 'id=name autocomplete="name"'),
        ("Email", "id=email type=email"),
        ("Phone number", "id=phone type=tel"),
        ("Address line 1", "id=street"),
        ("City", "id=city"),
        ("Postcode", "id=postcode"),
        ("Company", "id=company"),
        ("Job title", "id=job"),
        ("Website", "id=web type=url"),
        ("Date of birth", 'id=born type=date autocomplete="bday"'),
        ("State", "id=region"),
    )
) + (
    '<p><label>Country <select id=country><option value="">Choose</option>'
    "<option value=DE>Germany</option><option value=EG>Egypt</option></select></label></p>"
    "<button onclick=\"document.title='sent'\">Send</button>"
)


# ---- saying that details fit -------------------------------------------------------------------
FITS = "they fit empty fields on this page: "


def _offer(out: str) -> str:
    """The details SPA says fit, from its line above the page; "" without one."""
    line = next((x for x in out.splitlines() if FITS in x), "")
    assert not line or out.index(line) < out.index("<")  # above the page, never inside it
    return line.partition(FITS)[2].partition(".")[0]


def test_a_page_with_fitting_fields_says_so_first(desk: Desk) -> None:
    page = desk.open(
        "<label>Email <input id=e></label><label>City <input id=c value=Elsewhere></label>"
        "<label>Address line 2 <input></label><label>Shoe size <input></label>"
        "<label>Dietary needs <input></label><label>Confirm email <input></label>"
    )
    assert _offer(page) == "email"  # not what is held, not saved, unsure or an own answer
    assert "call browser_fill_profile" in page
    assert _offer(desk.do("browser_read")) == "email"
    assert _offer(desk.do("browser_read", query="City")) == "email"
    desk.quiet()


def test_the_line_comes_again_only_for_new_fields(desk: Desk) -> None:
    page = desk.open(
        "<label>Email <input id=e></label><label>Note <input id=note></label>"
        "<button onclick=\"more.innerHTML='<label>City <input id=c></label>'\">More</button>"
        "<div id=more></div>"
    )
    assert _offer(page) == "email"
    assert not _offer(desk.do("browser_type", n=_n(page, "Note"), text="hello"))
    more = re.search(r'\[(\d+)\] button "More"', page)
    assert more and _offer(desk.do("browser_click", n=int(more[1]))) == "email, city"
    filled = desk.do("browser_fill_profile")
    assert desk.held("#c") == "Riverton" and not _offer(filled)
    assert not _offer(desk.do("browser_read"))  # nothing is empty any more
    desk.quiet()


def test_nothing_is_offered_that_would_not_be_filled(desk: Desk) -> None:
    form = "<label>Email <input type=email></label>"
    assert not _offer(desk.open("<p>Only text</p>"))
    assert not _offer(desk.open('<input aria-label="Email" style="opacity:0"><button>Go</button>'))
    assert not _offer(desk.open("<label>Password <input type=password></label>"))
    desk.may_fill = False  # the tool is off, or nobody is there to ask
    assert not _offer(desk.open(form))
    desk.may_fill = True
    assert _offer(desk.open(form)) == "email"
    desk.store.clear()
    desk.store.save({}, ANSWERS)
    assert not _offer(desk.open(form))


# ---- filling -----------------------------------------------------------------------------------
def test_a_long_form_is_filled_in_one_call(desk: Desk) -> None:
    page = desk.open(f"<form onsubmit='return false'>{TWELVE}</form>")
    assert "Full name" in page
    out = desk.do("browser_fill_profile")
    assert [desk.held(f"#{i}") for i in ("name", "email", "phone", "street", "city")] == [
        "Alex Doe", "alex.doe@example.org", "+1 555 010 0199", "12 Example Street", "Riverton",
    ]  # fmt: skip
    assert desk.held("#country") == "EG" and desk.held("#born") == "1990-04-07"
    assert desk.held("#web") == "https://alexdoe.example/" and desk.held("#region") == "Northshire"
    assert "Filled in 12 fields" in out
    assert 'textbox "Email" = (your email)' in out
    assert '"Country" = (your country)' in out
    assert desk.js("document.title") == "Join"  # nothing was pressed
    again = desk.do("browser_fill_profile")
    assert "Already right" in again and "Filled in 0" not in again
    assert desk.filled[0]["end"] == "done" and desk.filled[0]["filled"] == 12
    assert "email" in desk.filled[0]["details"]
    desk.quiet(printed=True)  # the list offers the country as one of its choices


def test_what_is_left_alone_is_said_with_its_number(desk: Desk) -> None:
    page = desk.open(
        "<label>Email <input id=e></label><label>City <input id=c value=Elsewhere></label>"
        "<label>Address line 2 <input id=s></label><label>Shoe size <input id=z></label>"
        "<label>Dietary needs <input id=d></label>"
    )
    out = desk.do("browser_fill_profile")
    assert desk.held("#e") == SAVED["email"] and desk.held("#c") == "Elsewhere"
    assert desk.held("#d") == ""  # an own answer goes in only when it is named
    for label in ("City", "Address line 2", "Shoe size"):
        assert f"[{_n(page, label)}]" in out.split("Page:")[0], label
    named = desk.do("browser_fill_profile", only=["city", "Dietary needs"])
    assert desk.held("#c") == "Riverton" and desk.held("#d") == "No nuts please"
    assert "(your Dietary needs)" in named
    desk.quiet()


def test_already_right_is_what_the_page_holds_now(desk: Desk) -> None:
    desk.open("<label>Email <input id=e></label><label>City <input id=c></label>")
    desk.do("browser_fill_profile")
    desk.js("c.value = 'Elsewhere'")
    again = desk.do("browser_fill_profile")
    assert '"City": it holds something else' in again and again.count("Already right") == 1
    ready = desk.plan(only=["email"])
    desk.js("e.value = 'x@example.net'")
    assert '"Email": it changed meanwhile' in desk.fill(ready)
    desk.quiet()


TRAP = '<input id=trap aria-label="Phone number" type=tel {}>'
HIDDEN = {
    "display": TRAP.format('style="display:none"'),
    "visibility": TRAP.format('style="visibility:hidden"'),
    "collapse": TRAP.format('style="visibility:collapse"'),
    "opacity": TRAP.format('style="opacity:0"'),
    "no size": TRAP.format('style="width:0;height:0;padding:0;border:0"'),
    "one pixel": TRAP.format('style="width:1px;height:1px;padding:0;border:0;overflow:hidden"'),
    "clip path": TRAP.format('style="clip-path:inset(100%)"'),
    "clip": TRAP.format('style="position:absolute;clip:rect(0,0,0,0)"'),
    "left of the page": TRAP.format('style="position:absolute;left:-9999px"'),
    "above the page": TRAP.format('style="position:absolute;top:-9999px"'),
    "aria": TRAP.format("aria-hidden=true"),
    "aria above it": f"<div aria-hidden=true>{TRAP.format('')}</div>",
    "faded box": f'<div style="opacity:0">{TRAP.format("")}</div>',
    "closed box": f'<div style="height:0;overflow:hidden">{TRAP.format("")}</div>',
    "left of its box": '<div style="overflow:hidden;position:relative;width:200px;height:40px">'
    + TRAP.format('style="position:absolute;left:-400px"') + "</div>",
    "type hidden": "<label>Phone number <input id=trap type=hidden></label>",
    "shrunk box": f'<div style="transform:scale(0.01)">{TRAP.format("")}</div>',
    "a few pixels high": TRAP.format('style="height:5px;padding:0;border:0"'),
}  # fmt: skip


@pytest.mark.parametrize("how", list(HIDDEN))
def test_a_field_nobody_can_see_gets_nothing(desk: Desk, how: str) -> None:
    desk.open(f"<label>Email <input id=e></label>{HIDDEN[how]}")
    out = desk.do("browser_fill_profile")
    assert desk.held("#e") == SAVED["email"] and desk.held("#trap") == ""
    assert "Filled in 1 field " in out


_OVER = "position:absolute;left:0;top:0;width:100%;height:100%;background:#fff"
_BOX = '<div style="position:relative;width:240px;height:40px">{}{}</div>'
_TEL = '<input id=trap aria-label="Phone number" type=tel>'
COVERED = {
    "box": _BOX.format(_TEL, f'<div style="{_OVER}"></div>'),
    "banner": _TEL + f'<div style="{_OVER};position:fixed;height:200vh">Offers</div>',
    "opaque label": f'<label style="position:relative">{_TEL}<b style="{_OVER}"></b></label>',
    "drawn by its box": "<style>.d::after{content:'';" + _OVER + "}</style>"
    + _BOX.format(_TEL, "").replace("<div", "<div class=d"),
}  # fmt: skip
_CLEAR = "position:absolute;left:0;top:0;width:100%;height:100%"
IN_REACH = {
    "label that is clear": _BOX.format(
        _TEL, f'<label for=trap style="{_CLEAR}">Phone</label>'
    ),
    "icon that lets clicks through": _BOX.format(
        _TEL, f'<i style="{_CLEAR};pointer-events:none">x</i>'
    ),
    "far down": f'<div style="height:4000px"></div>{_TEL}',
    "under a fixed header": '<div style="height:2000px"></div>'
    '<div style="position:fixed;top:0;left:0;right:0;height:120px;'
    f'background:#fff">Menu</div>{_TEL}<div style="height:3000px"></div>'
    "<script>scrollTo(0, trap.offsetTop)</script>",
    "part of the field": '<div id=trap contenteditable role=textbox aria-label="Phone number" '
    'style="width:240px;height:40px"><p style="height:40px;margin:0"><br></p></div>',
}  # fmt: skip


@pytest.mark.parametrize("how", list(COVERED))
def test_a_covered_field_is_left_until_the_cover_is_gone(desk: Desk, how: str) -> None:
    desk.open(f"<div id=all>{COVERED[how]}</div>")
    with pytest.raises(ToolFailed, match="something covers it"):
        desk.do("browser_fill_profile")
    assert desk.held("#trap") == ""
    desk.js(f"all.innerHTML = {json.dumps(_TEL)}")
    desk.do("browser_fill_profile")
    assert desk.held("#trap") == SAVED["phone"]


@pytest.mark.parametrize("how", list(IN_REACH))
def test_a_field_a_person_can_use_is_filled(desk: Desk, how: str) -> None:
    desk.open(IN_REACH[how])
    desk.do("browser_fill_profile")
    assert desk.held("#trap").strip() == SAVED["phone"]


@pytest.mark.parametrize(
    ("frame", "cover", "filled"),
    [
        ("", "", True),
        ("transform:scale(0.02)", "", False),
        ("", f'<div style="{_OVER}"></div>', False),
    ],
)
def test_a_field_in_a_frame_is_judged_where_the_frame_is(
    desk: Desk, frame: str, cover: str, filled: bool
) -> None:
    desk.site.pages["/inner"] = _TEL
    inner = f'<iframe src="/inner" width=400 height=200 style="{frame}"></iframe>'
    desk.open(
        "<label>Email <input id=e></label>"
        f'<div style="position:relative;width:420px;height:220px">{inner}{cover}</div>'
    )
    desk.do("browser_fill_profile")
    held = desk.js("document.querySelector('iframe').contentDocument.querySelector('#trap').value")
    assert desk.held("#e") == SAVED["email"] and held == (SAVED["phone"] if filled else "")


def test_a_list_the_last_field_opened_does_not_cover_the_next(desk: Desk) -> None:
    desk.open(
        '<div style="position:relative"><label>Email <input id=e></label>'
        '<div id=l hidden style="position:absolute;top:20px;left:0;width:400px;height:200px;'
        'background:#fff">Nothing to offer</div></div><label>Phone <input id=t></label>'
        "<script>e.onfocus = () => l.hidden = false; e.onblur = () => l.hidden = true</script>"
    )
    desk.do("browser_fill_profile")
    assert desk.held("#e") == SAVED["email"] and desk.held("#t") == SAVED["phone"]


def test_what_came_up_since_the_last_read_is_told(desk: Desk) -> None:
    desk.open("<label>Email <input id=e></label>")
    desk.js("document.body.insertAdjacentHTML('beforeend', '<button>Next step</button>')")
    desk.plan()  # a question the user says no to
    assert '"Next step"' in desk.do("browser_scroll", direction="down")
    desk.js("document.body.insertAdjacentHTML('beforeend', '<button>Later step</button>')")
    assert '"Later step"' in desk.do("browser_fill_profile")


def test_the_name_of_a_detail_is_not_typed_as_if_it_were_the_detail(desk: Desk) -> None:
    page = desk.open("<label>Email <input id=e></label><label>Contact <input id=c></label>")
    desk.do("browser_fill_profile")
    for call in (
        lambda: desk.do("browser_type", n=_n(page, "Contact"), text="(your email)"),
        lambda: desk.do("browser_fill", fields={"Contact": "Me, (your email)"}),
    ):
        with pytest.raises(ToolFailed, match="browser_fill_profile"):
            call()
    assert desk.held("#c") == ""
    desk.do("browser_fill", fields={"Contact": "(your choice)"})
    assert desk.held("#c") == "(your choice)"


@pytest.mark.parametrize("how", ["display:none", "opacity:0"])
def test_a_field_hidden_after_the_yes_gets_nothing(desk: Desk, how: str) -> None:
    desk.open("<label>Email <input id=e></label><label>City <input id=c></label>")
    ready = desk.plan()
    desk.js(f"document.querySelector('#c').style = '{how}'")
    out = desk.fill(ready)
    assert desk.held("#e") == SAVED["email"] and desk.held("#c") == ""
    assert "Left alone" in out
    desk.quiet()


@pytest.mark.parametrize(
    "change",
    [
        "document.querySelector('label').firstChild.data = 'Work email of your friend '",
        "document.querySelector('#e').autocomplete = 'tel'",
        "document.querySelector('#e').readOnly = true",
        "document.querySelector('#e').disabled = true",
        "document.querySelector('#e').type = 'password'",
        "document.querySelector('#e').value = 'someone@example.net'",
        "document.querySelector('#e').outerHTML = '<input id=e>'",
    ],
)
def test_a_field_that_changed_after_the_yes_is_left_out(desk: Desk, change: str) -> None:
    desk.open("<label>Email <input id=e></label><label>City <input id=c></label>")
    ready = desk.plan()
    desk.js(change)
    out = desk.fill(ready)
    assert desk.held("#e") in ("", "someone@example.net") and desk.held("#c") == "Riverton"
    assert "Left alone" in out
    desk.quiet()


def test_a_frame_of_another_address_gets_nothing(desk: Desk) -> None:
    desk.site.pages["/inner"] = "<label>Email <input id=e></label>"
    frame = f'<iframe src="{desk.site.other}/inner" width=400 height=200></iframe>'
    desk.open(f"<label>City <input id=c></label>{frame}")
    out = desk.do("browser_fill_profile")
    inner = desk.session.call(
        lambda ctx: desk.session.page().frames[1].evaluate("document.querySelector('#e').value")
    )
    assert inner == "" and desk.held("#c") == "Riverton"
    assert "another site" in out
    desk.quiet()


def test_a_page_that_moved_to_another_address_after_the_yes_gets_nothing(desk: Desk) -> None:
    form = "<label>Email <input id=e></label>"
    desk.site.pages["/twin"] = form
    desk.open(form)
    ready = desk.plan()
    desk.session.call(lambda ctx: (desk.session.page().goto(f"{desk.site.other}/twin"), None)[1])
    with pytest.raises(ToolFailed, match="Nothing was typed") as failed:
        desk.fill(ready)
    assert failed.value.kind == "STALE_STATE" and desk.held("#e") == ""
    assert desk.filled[-1]["filled"] == 0 and desk.filled[-1]["end"] != "done"
    desk.quiet()


def test_a_page_that_leaves_in_the_middle_stops_everything(desk: Desk) -> None:
    desk.site.pages["/next"] = "<label>City <input id=c></label>"
    desk.open(
        f"<label>Email <input id=e oninput=\"location='{desk.site.other}/next'\"></label>"
        "<label>City <input id=c></label><label>Country <input></label>"
    )
    with pytest.raises(ToolFailed) as failed:
        desk.do("browser_fill_profile")
    assert "Not tried" in str(failed.value) and "[" in str(failed.value)
    desk.js("new Promise(r => setTimeout(r, 300))")
    assert desk.held("#c") == ""
    desk.quiet()


def test_a_changed_profile_stops_before_the_first_field(desk: Desk) -> None:
    desk.open("<label>Email <input id=e></label>")
    ready = desk.plan()
    desk.store.save({**SAVED, "email": "other@example.org"}, {})
    with pytest.raises(ToolFailed, match="changed their profile"):
        desk.fill(ready)
    assert desk.held("#e") == ""


def test_a_profile_cleared_in_the_middle_stops_the_rest(desk: Desk, monkeypatch) -> None:
    desk.open("<label>Email <input id=e></label><label>City <input id=c></label>")
    ready = desk.plan()
    filling = desk.veil.filling

    def and_clear(token: str, detail: str, value: str, url: str) -> None:
        filling(token, detail, value, url)
        desk.store.clear()

    monkeypatch.setattr(desk.veil, "filling", and_clear)
    fill = desk.tool("browser_fill_profile")
    with pytest.raises(ToolFailed, match="changed their profile"):
        fill.run(ready)
    assert desk.held("#c") == ""
    assert "browser_fill_profile" not in {t.name for t in desk.now()}


def test_cancel_stops_before_the_next_field(desk: Desk, monkeypatch) -> None:
    desk.open("<label>Email <input id=e></label><label>City <input id=c></label>")
    ready = desk.plan()
    filling = desk.veil.filling

    def and_cancel(token: str, detail: str, value: str, url: str) -> None:
        filling(token, detail, value, url)
        desk.session.cancel_pending()

    monkeypatch.setattr(desk.veil, "filling", and_cancel)
    with pytest.raises(ToolFailed, match="Not tried"):
        desk.fill(ready)
    assert desk.held("#c") == ""
    desk.quiet()


def test_a_country_known_by_its_code_and_one_not_offered(desk: Desk) -> None:
    desk.open(
        "<label>Country <select id=a><option value=''>Choose</option>"
        "<option value=EG>Egypt (Misr)</option><option value=FR>France</option></select></label>"
    )
    desk.do("browser_fill_profile")
    assert desk.held("#a") == "EG"
    desk.open(
        "<label>Country <select id=a><option value=''>Choose</option>"
        "<option>France</option></select></label>"
    )
    with pytest.raises(ToolFailed, match="does not offer") as failed:
        desk.do("browser_fill_profile")
    assert desk.held("#a") == "" and "Egypt" not in str(failed.value)


def test_a_refused_value_is_not_quoted(desk: Desk) -> None:
    desk.open(
        "<label>Postcode <input id=p oninput=\"this.value='x' + this.value\"></label>"
        "<label>City <input id=c onblur=\"this.value=this.value+' '+this.value\"></label>"
        "<label>Email <input id=e></label>"
    )
    out = desk.do("browser_fill_profile")
    assert "Left alone" in out or "Check" in out
    desk.quiet()


def test_a_dialog_in_the_middle_stops_and_is_told_without_the_value(desk: Desk) -> None:
    desk.open(
        "<label>Email <input id=e oninput=\"alert('Is ' + this.value + ' yours?')\"></label>"
        "<label>City <input id=c></label>"
    )
    with pytest.raises(ToolFailed, match="dialog"):
        desk.do("browser_fill_profile")
    assert desk.held("#c") == ""
    assert "(your email)" in desk.said[-1]
    desk.quiet()


# ---- hiding ------------------------------------------------------------------------------------
ECHO = """
<form action="/next"><label>First name <input id=f name=first></label>
<label>Email <input id=e name=mail></label><label>City <input id=c name=city></label>
<label>Full name <input id=n name=who></label>
<label>Notes <input id=copy></label><p id=said></p><button>Go</button></form>
<script>
const all = () => [...document.querySelectorAll('input:not(#copy)')].map(i => i.value).join(' / ');
document.addEventListener('input', () => {
  said.textContent = 'You wrote ' + all(); document.title = 'Hi ' + e.value;
  copy.value = e.value; history.replaceState(0, '', '?w=' + encodeURIComponent(all()));
});
</script>"""


def test_a_page_that_reads_back_what_was_typed_tells_the_model_nothing(desk: Desk) -> None:
    desk.open(ECHO)
    out = desk.do("browser_fill_profile")
    assert SAVED["email"] in desk.js("document.title") and "%40" in desk.js("location.href")
    assert "(your email)" in out
    page = desk.do("browser_read")
    assert '"Notes" = (your email)' in page and "You wrote" in page
    desk.do("browser_tabs", action="list")
    desk.do("browser_scroll", direction="down")
    desk.site.pages["/next"] = "<title>Next</title><p id=p></p><script>p.textContent = " + (
        "decodeURIComponent(location.search)</script>"
    )
    desk.do("browser_click", n=_n(page, "Go"))
    assert "mail=alex.doe%40example.org" in desk.js("location.href")
    desk.do("browser_read")
    desk.do("browser_back")
    desk.quiet(printed=True)  # the page writes them in its text


def test_a_guess_is_not_confirmed_by_search_or_wait(desk: Desk, monkeypatch) -> None:
    from spa_core.tools.builtin.browser import navigation

    monkeypatch.setattr(navigation, "MAX_WAIT_S", 0.6)
    desk.open(ECHO)
    desk.do("browser_fill_profile")
    right = desk.do("browser_read", query="90210")
    wrong = desk.do("browser_read", query="80203")
    assert right == wrong
    assert "Nothing matched" in right
    said = []
    for guess in (SAVED["email"], "someone.else@example.org"):
        with pytest.raises(ToolFailed) as failed:
            desk.do("browser_wait", text=guess)
        said.append((str(failed.value), failed.value.kind))
    assert said[0] == said[1]
    desk.do("browser_wait", text="you  WROTE")  # what is not hidden is found
    assert '"First name"' in desk.do("browser_read", query="first name")
    desk.said = [s for s in desk.said if "'query'" not in s and "'text'" not in s]
    desk.quiet(printed=True)  # the page writes them in its text


def test_a_search_does_not_find_a_common_word_that_only_a_field_holds(desk: Desk) -> None:
    desk.open(
        "<label>City <input id=c></label><label>From <input id=f name=start></label>"
        "<label>State <input></label><button>Go</button>"
    )
    desk.do("browser_fill_profile")
    desk.js("f.value = c.value")
    assert desk.held("#f") == SAVED["city"]
    right = desk.do("browser_read", query="Riverton")
    assert right == desk.do("browser_read", query="Lakeside") and "Nothing matched" in right


def test_a_list_that_goes_back_to_the_users_country_does_not_say_it(desk: Desk) -> None:
    """The second list was not filled in by SPA, but holds the same in the end."""
    desk.open(
        "<label>Country <input id=c></label><label>Trip to <select id=t><option>Choose"
        "<option>Egypt<option>Norway</select></label><label>Notes <input id=n></label>"
        "<script>n.oninput = () => t.value = 'Egypt'</script>"
    )
    desk.do("browser_fill_profile")
    with pytest.raises(ToolFailed) as failed:
        desk.do("browser_fill", fields={"Trip to": "Norway", "Notes": "Window seat"})
    said = str(failed.value)
    assert "after leaving it shows" in said and "'(your country)'" in said
    assert "shows 'Egypt'" not in said


def test_a_guess_beside_a_common_word_is_not_confirmed_on_a_long_page(desk: Desk) -> None:
    links = "".join(f"<button>Place {i}</button>" for i in range(260))
    desk.open(
        f"<label>Postcode <input id=c></label>{links}"
        "<button id=late>Later</button><p><button>Place last</button> <span id=s></span></p>"
    )
    desk.do("browser_fill_profile")
    desk.js("late.textContent = 'Place ' + c.value; s.textContent = c.value")
    right = desk.do("browser_read", query="90210 place")
    wrong = desk.do("browser_read", query="80203 place")
    assert right == wrong and '"Place last"' in desk.do("browser_read", query="place last")


def test_a_common_word_stays_readable_beside_the_field_that_holds_it(desk: Desk) -> None:
    page = desk.open(
        "<label>City <input id=c></label><label>From <input id=f></label>"
        "<button id=b>Trips</button><p id=s></p>"
    )
    desk.do("browser_fill_profile")
    desk.js(
        "f.value = c.value; b.textContent = `Trips from ${c.value}`;"
        "s.textContent = `Six trains leave ${c.value} today`"
    )
    out = desk.do("browser_read")
    assert "Six trains leave Riverton today" in out and '"Trips from Riverton"' in out
    assert f'[{_n(page, "City")}] textbox "City" = (your city)' in out
    assert f'[{_n(page, "From")}] textbox "From" = (your city)' in out


def test_waiting_goes_on_while_the_page_loads_anew(desk: Desk) -> None:
    desk.site.pages["/next"] = "<p>Welcome back</p>"
    desk.open("<button>Hold on</button><script>setTimeout(() => location = '/next', 1500)</script>")
    assert "Welcome back" in desk.do("browser_wait", text="welcome back")


def test_errors_and_stale_numbers_say_no_value(desk: Desk) -> None:
    page = desk.open(
        "<label>Email <input id=e></label><label>Full name <input id=n></label>"
        "<button id=b>Open</button><button id=gone>Later</button>"
        "<div id=over hidden style='position:fixed;inset:0;background:#fff'></div>"
    )
    desk.do("browser_fill_profile")
    desk.js(
        "over.hidden = false; over.textContent = 'Welcome ' + e.value + ' ' + n.value;"
        "gone.textContent = 'Later ' + e.value"
    )
    open_n = _n(page, "Open")
    with pytest.raises(ToolFailed):
        desk.do("browser_click", n=open_n)
    desk.do("browser_read")
    desk.js("gone.remove(); document.querySelector('#b').remove()")
    with pytest.raises(ToolFailed):
        desk.do("browser_click", n=open_n)
    with pytest.raises(ToolFailed):
        desk.do("browser_click", n=9999)
    desk.quiet()


def test_filling_and_typing_over_a_detail_does_not_say_what_was_there(desk: Desk) -> None:
    page = desk.open(
        "<label>City <input id=c oninput=\"this.value='Riverton'\"></label>"
        "<label>State <input id=r></label>"
    )
    desk.do("browser_fill_profile")
    with pytest.raises(ToolFailed):
        desk.do("browser_fill", fields={"City": "Lakeside"})
    with pytest.raises(ToolFailed):
        desk.do("browser_type", n=_n(page, "City"), text="Lakeside")
    desk.quiet()
    out = desk.do("browser_fill", fields={"State": "Southshire"})
    assert "Southshire" in out and desk.held("#r") == "Southshire"
    assert '"State" = Southshire' in desk.do("browser_read")


def test_another_field_the_page_puts_a_detail_into_is_not_quoted(desk: Desk) -> None:
    desk.open(
        "<label>City <input id=c></label>"
        "<label>Notes <input oninput=\"this.value='Riverton'\"></label>"
        "<label>More <input onblur=\"this.value='Riverton'\"></label>"
    )
    desk.do("browser_fill_profile")
    with pytest.raises(ToolFailed) as failed:
        desk.do("browser_fill", fields={"Notes": "hello", "More": "hello"})
    assert str(failed.value).count("it shows '(your city)'") == 2
    desk.quiet()


def test_a_short_detail_is_in_no_answer_about_its_field(desk: Desk) -> None:
    """Too short to be replaced in running text, so the answers must not quote it at all."""
    desk.store.save({"given_name": "Zoé"}, {})
    page = desk.open(
        "<label>First name <input id=f oninput=\"this.value='Zoé'\"></label>"
        "<label>Given name <input id=g onblur=\"this.value='Zoé'\"></label>"
    )
    desk.do("browser_fill_profile")
    assert desk.held("#f") == desk.held("#g") == "Zoé"
    for label in ("First name", "Given name"):
        with pytest.raises(ToolFailed):
            desk.do("browser_fill", fields={label: "Max"})
    with pytest.raises(ToolFailed):
        desk.do("browser_type", n=_n(page, "First name"), text="Max")
    desk.do("browser_read")
    assert "(your given name)" in desk.said[-1]
    assert "Zoé" not in "".join(desk.said)
    guess = desk.do("browser_fill", fields={"Given name": "Zoé"})
    assert "already" not in guess.casefold()


def test_a_button_is_still_judged_by_what_the_page_calls_it(desk: Desk) -> None:
    desk.store.save(SAVED, {"Reason": "Delete everything now"})
    page = desk.open("<label>Reason <input id=r></label><button>Delete everything now</button>")
    n = _n(page, "Delete everything now")
    desk.do("browser_fill_profile", only=["Reason"])
    shown = desk.do("browser_read")
    assert f'[{n}] button "(your Reason)"' in shown
    assert desk.tool("browser_click").risk_for({"n": n}) == "destructive"
    # A field whose text sounds like an action is still the same field.
    assert "Filled" in desk.do("browser_fill", fields={"Reason": "Moving"})


@pytest.fixture
def behind(desk: Desk) -> Iterator[Desk]:
    """A page that got the user's postcode, and a page of another site opened after it."""
    desk.open(
        "<label>Postcode <input id=p></label><a id=a href='data:text/plain,hi'>Get</a>"
        "<script>name = 'first'</script>"
    )
    desk.do("browser_fill_profile")
    desk.js("document.title = 'Near ' + p.value; history.replaceState(0, '', '?near=' + p.value)")
    desk.site.pages["/news"] = "<title>News</title><p>Today</p>"
    elsewhere = desk.site.url.replace("127.0.0.1", "localhost") + "/news"
    desk.do("browser_open", url=elsewhere, new_tab=True)
    yield desk
    _in_first(desk, "name = ''; location = 'about:blank'")


def _in_first(desk: Desk, script: str) -> None:
    def run(ctx: Any) -> None:
        next(p for p in ctx.pages if p.evaluate("name") == "first").evaluate(script)

    desk.session.call(run)


def test_the_list_of_tabs_hides_each_with_its_own_address(behind: Desk) -> None:
    out = behind.do("browser_tabs", action="list")
    assert "Near (your postcode)" in out and "near=(your postcode)" in out and "News" in out
    behind.quiet()


def test_a_dialog_of_a_page_behind_says_no_value(behind: Desk) -> None:
    behind.session.task_running = True
    _in_first(behind, "setTimeout(() => confirm('Send it to ' + p.value + '?'), 50)")
    assert "Send it to (your postcode)?" in behind.do("browser_wait", seconds=1)
    behind.quiet()


def test_a_download_of_a_page_behind_says_no_value(behind: Desk) -> None:
    behind.session.task_running = True
    _in_first(behind, "a.download = `Shops near ${p.value}.txt`; setTimeout(() => a.click(), 50)")
    out = behind.do("browser_wait", seconds=1.5)
    assert behind.downloads and "Shops near (your postcode)" in out
    behind.allowed = []  # SPA stops it
    _in_first(behind, "setTimeout(() => a.click(), 50)")
    out = behind.do("browser_wait", seconds=1.5)
    assert "started a download of Shops near (your postcode).txt. SPA stopped it" in out
    behind.quiet()


@pytest.mark.parametrize(
    "name", ["(your email)", "(your%20email)", "(your+email)", "%28Your%20email%29"]
)
def test_an_address_with_a_name_in_place_of_a_detail_is_not_opened(desk: Desk, name: str) -> None:
    desk.open("<p>Hello</p>")
    with pytest.raises(ToolFailed, match="link or button") as failed:
        desk.do("browser_open", url=f"{desk.site.url}/copied?mail={name}")
    assert failed.value.kind == "INVALID_ARGS"
    assert not any("/copied" in asked for asked in desk.site.asked)


def test_a_download_named_after_the_user_is_logged_without_the_name(desk: Desk) -> None:
    name = quote(SAVED["email"])
    page = desk.open(f'<a href="data:text/plain,hi" download="{name.replace("%40", "@")}">Get</a>')
    desk.do("browser_click", n=_n(page, "Get"))
    assert desk.downloads
    desk.quiet()


def test_a_sign_in_card_says_no_value(desk: Desk) -> None:
    page = desk.open("<label>Password <input type=password></label>")
    with pytest.raises(NeedsUser) as need:
        desk.do("browser_type", n=_n(page, "Password"), text="x")
    assert need.value.action == "sign_in_window" and need.value.url.startswith(desk.site.url)


# ---- no pictures -------------------------------------------------------------------------------
def _look(desk: Desk) -> str:
    return desk.do("browser_read", include_screenshot=True)


def test_no_picture_while_the_page_shows_a_detail(desk: Desk) -> None:
    desk.open("<label>Region <input id=r></label><p id=p>Hello</p><button>Go</button>")
    assert images_of(_look(desk))
    desk.do("browser_fill_profile")
    out = _look(desk)
    assert not images_of(out) and "No picture" in out
    assert browser_shows(desk.veil, desk.session)
    desk.js("r.value = ''")
    assert images_of(_look(desk)) and not browser_shows(desk.veil, desk.session)
    desk.js(f"p.textContent = {json.dumps(SAVED['phone'])}")
    assert not images_of(_look(desk))
    desk.js("p.textContent = 'Hello'; r.placeholder = 'Northshire'")
    assert images_of(_look(desk))  # a common word outside a field
    desk.js(f"r.placeholder = {json.dumps(SAVED['email'])}")
    assert not images_of(_look(desk))


def test_computer_use_tells_the_real_browser_from_other_apps(desk: Desk) -> None:
    desk.open("<p>Hello</p>")
    own = OwnBrowser(desk.veil, desk.session, shows=lambda: True)
    pid = desk.session.pid()
    assert isinstance(pid, int)
    said = json.dumps({"text": SAVED["email"], "structured": None, "images": []})
    read = own.raw("get_window_state", lambda args: said)
    assert SAVED["email"] not in read({"pid": pid})
    assert SAVED["email"] in read({"pid": pid + 1})


def test_no_picture_when_the_browser_does_not_answer(desk: Desk, monkeypatch) -> None:
    desk.open("<p>Hello</p>")
    assert not browser_shows(desk.veil, desk.session)

    def late(fn: Callable[..., Any], timeout: float = 0) -> Any:
        raise TimeoutError

    monkeypatch.setattr(desk.session, "call", late)
    assert browser_shows(desk.veil, desk.session)
    closed = BrowserSession(Path("unused"))
    assert not browser_shows(desk.veil, closed)
