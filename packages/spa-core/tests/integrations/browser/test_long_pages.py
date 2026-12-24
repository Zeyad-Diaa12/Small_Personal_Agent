"""Long pages, visibility, safety pass, ordering, and duplicate numbers (ADR-0076)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView, StaleRead
from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.builtin.browser.runner import BrowserRunner


@pytest.fixture
def html_server() -> Iterator[tuple[str, dict[str, str]]]:
    """Serve in-memory HTML pages on 127.0.0.1 for tests that generate thousands of controls."""
    pages: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            key = self.path.split("?", 1)[0]
            if key not in pages:
                self.send_response(404)
                self.end_headers()
                return
            body = pages[key].encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", pages
    finally:
        server.shutdown()
        server.server_close()


def _read(
    session: BrowserSession,
    url: str | None = None,
    *,
    query: str | None = None,
    since: PageView | None = None,
) -> PageView:
    def go(ctx: object) -> PageView:
        if url:
            session.page().goto(url)
        return reader.read(session.page(), query=query, since=since)

    return session.call(go)


def test_constants_and_element_defaults() -> None:
    assert reader.MAX_SHOWN == 200
    assert reader.MAX_SCANNED == 2000
    el = Element(n=1, role="textbox", name="Email", value="", frame="", kind="")
    assert el.autocomplete == ""
    assert el.required is False
    assert el.invalid is False
    assert el.error == ""
    assert el.input_type == ""


def test_format_view_counts_and_field_marks() -> None:
    shown = [
        Element(n=i, role="button", name=f"B{i}", value="", frame="", kind="")
        for i in range(1, 201)
    ]
    all_els = [
        *shown,
        *[
            Element(n=i, role="button", name=f"B{i}", value="", frame="", kind="")
            for i in range(201, 344)
        ],
    ]
    view = PageView(
        "e1",
        "https://example.org/",
        "Long",
        shown,
        "body",
        344,
        all_elements=all_els,
        total_controls=343,
        incomplete=False,
    )
    out = reader.format_view(view)
    assert "Showing 200 of 343 controls. Use query to find others." in out

    incomplete_view = PageView(
        "e1",
        "https://example.org/",
        "Huge",
        shown,
        "body",
        2001,
        all_elements=all_els,
        total_controls=2000,
        incomplete=True,
    )
    inc_out = reader.format_view(incomplete_view)
    assert "2000" in inc_out and "too long to check completely" in inc_out

    req = Element(n=1, role="textbox", name="Email", value="", frame="", kind="", required=True)
    bad = Element(
        n=2,
        role="textbox",
        name="Phone",
        value="123",
        frame="",
        kind="",
        invalid=True,
        error="Include country code",
    )
    plain = Element(n=3, role="button", name="Send", value="", frame="", kind="")
    assert "required" in reader.line(req)
    assert "invalid" in reader.line(bad) and "Include country code" in reader.line(bad)
    assert reader.line(plain) == '[3] button "Send"'


def test_only_matches_words_in_any_order_all_first() -> None:
    els = [
        Element(n=1, role="button", name="Save draft", value="", frame="", kind=""),
        Element(n=2, role="button", name="Email draft", value="", frame="", kind=""),
        Element(n=3, role="button", name="Send email report", value="", frame="", kind=""),
        Element(n=4, role="button", name="Report summary email", value="", frame="", kind=""),
    ]
    view = PageView(
        "e1",
        "https://example.org/",
        "X",
        els[:1],
        "Report email",
        5,
        all_elements=els,
        total_controls=4,
    )
    found = reader.only(view, "report email")
    assert [e.n for e in found.elements] == [3, 4, 2]


@pytest.mark.browser
def test_form_after_300_buttons_is_found_by_query_label_and_number(
    session: BrowserSession, html_server: tuple[str, dict[str, str]]
) -> None:
    base, pages = html_server
    buttons = "".join(f"<button>Item {i}</button>" for i in range(1, 280))
    tail = "".join(f"<button>Tail {i}</button>" for i in range(1, 22))
    pages["/long.html"] = (
        "<!doctype html><title>Long</title><body>"
        + buttons
        + "<form>"
        + '<label for="fn">Full name</label>'
        + '<input id="fn" name="full_name" type="text" required autocomplete="name">'
        + '<label for="em">Contact email</label>'
        + '<input id="em" name="email" type="email" autocomplete="email">'
        + '<label for="dt">Visit date</label><input id="dt" name="visit_date" type="date">'
        + '<label for="ph">Phone</label>'
        + '<input id="ph" name="phone" type="tel" aria-invalid="true" aria-errormessage="ph-err">'
        + '<span id="ph-err">Include country code</span>'
        + '<button type="submit">Submit booking</button>'
        + "</form>"
        + tail
        + "</body>"
    )
    full = _read(session, f"{base}/long.html")
    assert full.total_controls == 305
    assert len(full.all_elements) == 305
    assert len(full.elements) == reader.MAX_SHOWN
    assert not full.incomplete
    assert "Showing 200 of 305 controls. Use query to find others." in reader.format_view(full)

    # Found by query (even though past 200)
    by_query = _read(session, query="contact email")
    assert any(e.name == "Contact email" for e in by_query.elements)
    em = next(e for e in by_query.elements if e.name == "Contact email")
    assert em.autocomplete == "email" and em.input_type == "email"

    # Found by label and by number on the full view
    by_label = next(e for e in full.all_elements if e.name == "Full name")
    assert by_label.required is True and by_label.autocomplete == "name"
    assert full.element(by_label.n) == by_label
    assert (
        session.call(
            lambda ctx: reader.locate(session.page(), full, by_label.n).get_attribute("name")
        )
        == "full_name"
    )

    ph = next(e for e in full.all_elements if e.name == "Phone")
    # Re-read with query so full error details are guaranteed
    ph_q = _read(session, query="phone")
    ph_full = next(e for e in ph_q.elements if e.name == "Phone")
    assert ph_full.invalid is True
    assert ph_full.error == "Include country code"
    assert ph.n == ph_full.n  # number kept its meaning across reads


@pytest.mark.browser
def test_person_can_see_hides_unseen_fields_and_keeps_usable_ones(
    session: BrowserSession, html_server: tuple[str, dict[str, str]], tmp_path: Path
) -> None:
    base, pages = html_server
    pages["/vis.html"] = """<!doctype html><title>Vis</title>
<style>
  .sr-clip {
    position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0);
  }
  .clip-path { clip-path: inset(50%); }
  .off-page { position: absolute; left: -9999px; }
  .hidden-wrap { opacity: 0; }
</style>
<body>
  <label for="seen-top">Visible field</label><input id="seen-top" type="text">
  <label for="h-aria">Aria hidden</label><input id="h-aria" type="text" aria-hidden="true">
  <div aria-hidden="true">
    <label for="h-aria-parent">Aria parent hidden</label><input id="h-aria-parent" type="text">
  </div>
  <label for="h-clip">Clipped field</label><input id="h-clip" type="text" class="sr-clip">
  <label for="h-cpath">Clip path field</label><input id="h-cpath" type="text" class="clip-path">
  <label for="h-alpha">Transparent field</label><input id="h-alpha" type="text" style="opacity:0">
  <div class="hidden-wrap">
    <label for="h-alpha-p">Alpha parent</label><input id="h-alpha-p" type="text">
  </div>
  <label for="h-off">Off page field</label><input id="h-off" type="text" class="off-page">

  <input id="cb" type="checkbox" class="sr-clip">
  <label for="cb">Agree to terms</label>
  <input id="up" type="file" style="opacity:0; position:absolute; width:1px; height:1px;">
  <label for="up">Upload document</label>
  <input id="up2" type="file" style="display:none">
  <label for="up2">Attach receipt</label>

  <div style="margin-top: 2500px">
    <label for="fold">Below fold field</label><input id="fold" type="text">
  </div>
</body>"""
    view = _read(session, f"{base}/vis.html")
    names = {e.name for e in view.elements}
    assert "Visible field" in names
    assert "Below fold field" in names
    assert "Agree to terms" in names
    assert "Upload document" in names
    assert "Attach receipt" in names
    for hidden in (
        "Aria hidden",
        "Aria parent hidden",
        "Clipped field",
        "Clip path field",
        "Transparent field",
        "Alpha parent",
        "Off page field",
    ):
        assert hidden not in names, hidden

    # Check box and file field remain usable through their located elements
    cb = next(e for e in view.elements if e.name == "Agree to terms")
    assert cb.role == "checkbox"
    session.call(
        lambda ctx: reader.locate(session.page(), view, cb.n).set_checked(True, force=True)
    )
    assert session.call(lambda ctx: reader.locate(session.page(), view, cb.n).is_checked())

    sample = tmp_path / "note.txt"
    sample.write_text("hello", encoding="utf-8")
    up = next(e for e in view.elements if e.name == "Upload document")
    assert up.input_type == "file"
    session.call(lambda ctx: reader.locate(session.page(), view, up.n).set_input_files(str(sample)))
    assert (
        session.call(
            lambda ctx: reader.locate(session.page(), view, up.n).evaluate("e => e.files[0]?.name")
        )
        == "note.txt"
    )

    # Standalone personCanSee works on a single element
    seen_top = session.call(
        lambda ctx: session.page().locator("#seen-top").evaluate(reader.PERSON_CAN_SEE)
    )
    hidden_off = session.call(
        lambda ctx: session.page().locator("#h-off").evaluate(reader.PERSON_CAN_SEE)
    )
    assert seen_top is True and hidden_off is False


@pytest.mark.browser
def test_safety_pass_finds_card_beyond_limit_shadow_and_frame(
    session: BrowserSession, html_server: tuple[str, dict[str, str]]
) -> None:
    base, pages = html_server
    many = "".join(f"<button>Btn {i}</button>" for i in range(2100))

    # 1. After 2,100 controls
    pages["/card-late.html"] = (
        f"<!doctype html><title>Late</title><body>{many}"
        '<input autocomplete="cc-number" aria-label="Card"></body>'
    )
    v1 = _read(session, f"{base}/card-late.html")
    assert v1.incomplete is True
    assert v1.payment_fields is True
    assert "card" in v1.kinds

    # 2. In an open shadow root
    pages["/card-shadow.html"] = (
        f"<!doctype html><title>Shadow</title><body>{many}<pay-box></pay-box>"
        "<script>customElements.define('pay-box', class extends HTMLElement {"
        "connectedCallback() { this.attachShadow({mode:'open'}).innerHTML = "
        '\'<input autocomplete="cc-number" aria-label="Card">\'; }});</script></body>'
    )
    v2 = _read(session, f"{base}/card-shadow.html")
    assert v2.incomplete is True
    assert v2.payment_fields is True
    assert "card" in v2.kinds

    # 3. In a second shown frame
    pages["/pay-frame.html"] = (
        "<!doctype html><title>Pay</title><body>"
        '<input autocomplete="cc-number" aria-label="Card"></body>'
    )
    pages["/card-frame.html"] = (
        f"<!doctype html><title>Frame</title><body>{many}"
        '<iframe src="/pay-frame.html" width="200" height="80"></iframe></body>'
    )
    v3 = _read(session, f"{base}/card-frame.html")
    assert v3.incomplete is True
    assert v3.payment_fields is True
    assert "card" in v3.kinds

    # 4. 2,100 plain controls: incomplete True, payment_fields False, click asks no more than today
    pages["/plain-2100.html"] = f"<!doctype html><title>Plain</title><body>{many}</body>"
    v4 = _read(session, f"{base}/plain-2100.html")
    assert v4.incomplete is True
    assert v4.payment_fields is False
    assert v4.kinds == set()
    runner = BrowserRunner(session, list, list, lambda: Path(), lambda _: None)
    runner.current = v4
    assert runner.pays_page() is False
    assert runner.click_kind({"n": v4.elements[0].n}) is None


@pytest.mark.browser
def test_duplicate_number_in_same_frame_or_two_frames_raises_stale(
    session: BrowserSession, html_server: tuple[str, dict[str, str]]
) -> None:
    base, pages = html_server
    pages["/dup.html"] = (
        "<!doctype html><title>Dup</title><body>"
        '<button id="a">One</button><button id="b">Two</button></body>'
    )
    view = _read(session, f"{base}/dup.html")
    first = view.elements[0]
    session.call(
        lambda ctx: session.page().evaluate(
            "tok => { document.getElementById('b').setAttribute('data-spa-n', tok); }", first.token
        )
    )
    with pytest.raises(StaleRead):
        session.call(lambda ctx: reader.locate(session.page(), view, first.n))

    pages["/other.html"] = (
        '<!doctype html><title>Other</title><body><button id="c">Three</button></body>'
    )
    pages["/dup-frames.html"] = (
        "<!doctype html><title>DupF</title><body>"
        '<button id="a">One</button>'
        '<iframe src="/other.html" width="200" height="80"></iframe></body>'
    )
    vf = _read(session, f"{base}/dup-frames.html")
    btn = next(e for e in vf.elements if e.name == "One")
    session.call(
        lambda ctx: (
            session.page()
            .frames[1]
            .evaluate(
                "tok => { document.getElementById('c').setAttribute('data-spa-n', tok); }",
                btn.token,
            )
        )
    )
    with pytest.raises(StaleRead):
        session.call(lambda ctx: reader.locate(session.page(), vf, btn.n))


@pytest.mark.browser
def test_ranking_puts_search_dialog_and_viewport_before_others(
    session: BrowserSession, html_server: tuple[str, dict[str, str]]
) -> None:
    base, pages = html_server
    above = "".join(
        f'<button style="display:block;height:40px">Spacer {i}</button>' for i in range(240)
    )
    pages["/rank.html"] = (
        "<!doctype html><title>Rank</title><body>"
        + above
        + '<button style="position:fixed;top:10px;left:10px">On screen action</button>'
        + "<dialog open><button>Dialog confirm</button></dialog>"
        + '<button id="target">Special needle</button>'
        + "</body>"
    )
    # Scroll to top so the 240 spacer buttons are mostly off-screen below
    view = _read(session, f"{base}/rank.html")
    names = {e.name for e in view.elements}
    assert "On screen action" in names
    assert "Dialog confirm" in names

    # With search query, match past 200 is included
    found = _read(session, query="special needle")
    assert any(e.name == "Special needle" for e in found.elements)


@pytest.mark.browser
def test_browser_read_tool_passes_query_to_reader_on_long_page(
    session: BrowserSession, html_server: tuple[str, dict[str, str]], tmp_path: Path
) -> None:
    from spa_core.tools.builtin.browser import browser_tools

    base, pages = html_server
    buttons = "".join(f"<button>Spacer {i}</button>" for i in range(1, 281))
    tail = "".join(f"<button>Tail {i}</button>" for i in range(1, 21))
    pages["/tool-long.html"] = (
        "<!doctype html><title>ToolLong</title><body>"
        + buttons
        + "<form>"
        + '<label for="note">Delivery note</label>'
        + '<input id="note" name="delivery_note" type="text">'
        + '<button type="submit">Save note</button>'
        + "</form>"
        + tail
        + "</body>"
    )
    tools = {t.name: t for t in browser_tools(session, list, lambda: [str(tmp_path)])}
    opened = tools["browser_open"].run({"url": f"{base}/tool-long.html"})
    assert "Showing 200 of 302 controls. Use query to find others." in opened

    hit = tools["browser_read"].run({"query": "delivery note"})
    assert '"Delivery note"' in hit
    assert "Nothing matched" not in hit

    miss = tools["browser_read"].run({"query": "zzzznomatch"})
    assert "but this text does" not in miss
    assert 'Nothing matched "zzzznomatch"; here is the whole page.' in miss
    assert "Showing 200 of 302 controls. Use query to find others." in miss


@pytest.mark.browser
def test_a_read_that_matches_only_text_starts_with_that_text(
    session: BrowserSession, html_server: tuple[str, dict[str, str]], tmp_path: Path
) -> None:
    """The answer is often in a sentence, not on a button. On a long page it stood behind
    everything else, under "Nothing matched"."""
    from spa_core.tools.builtin.browser import browser_tools

    base, pages = html_server
    lines = "".join(f"<p>Paragraph {i} about boats.</p>" for i in range(400))
    pages["/terms.html"] = (
        "<!doctype html><title>Terms</title><button>Contact</button>"
        f"{lines}<p>The refund window is 41 days.</p>"
    )
    tools = {t.name: t for t in browser_tools(session, list, lambda: [str(tmp_path)])}
    tools["browser_open"].run({"url": f"{base}/terms.html"})
    out = tools["browser_read"].run({"query": "refund window"})
    assert "Nothing matched" not in out
    assert out.index("The refund window is 41 days.") < 500
    assert '"Contact"' in out, "the controls are there too, so no number is guessed"
    many = tools["browser_read"].run({"query": "boats"})
    assert many.index("Here is the whole page") < 2600


@pytest.mark.browser
def test_active_form_beats_offscreen_controls(
    session: BrowserSession, html_server: tuple[str, dict[str, str]]
) -> None:
    base, pages = html_server
    spacers = "".join(
        f'<button style="display:block;height:40px">Spacer {i}</button>' for i in range(250)
    )
    pages["/active-form.html"] = (
        "<!doctype html><title>ActiveForm</title><body>"
        + spacers
        + '<form><input id="f1" aria-label="First field"><input id="f2" aria-label="Second field">'
        + "<button>Form submit</button></form>"
        + "</body>"
    )
    session.call(lambda ctx: session.page().goto(f"{base}/active-form.html"))
    session.call(lambda ctx: session.page().locator("#f1").focus())
    session.call(lambda ctx: session.page().evaluate("window.scrollTo(0, 0)"))
    view = _read(session)
    names = {e.name for e in view.elements}
    assert {"First field", "Second field", "Form submit"} <= names
