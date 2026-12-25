"""Common layouts for what a person can see, diffs on long pages, and field kinds (ADR-0076)."""

from __future__ import annotations

import pytest
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.integrations.browser.session import BrowserSession

FILL = "<div style='height:2000px'>long</div>"

# Each entry: (name, html, scroll_y, must_list, must_not_list)
LAYOUTS = [
    (
        "app shell, inner scroller",
        "<style>html,body{height:100%;margin:0;overflow:hidden}#a{height:100vh;overflow:hidden}"
        "main{height:100%;overflow:auto}</style><div id=a><main>"
        + FILL
        + "<button>Below</button></main></div>",
        0,
        {"Below"},
        set(),
    ),
    (
        "body hidden, inner scroller",
        "<style>body{margin:0;overflow:hidden;height:100vh}main{height:100vh;overflow-y:scroll}"
        "</style><main>" + FILL + "<button>Below</button></main>",
        0,
        {"Below"},
        set(),
    ),
    (
        "pop-up opened after scrolling",
        FILL
        + "<div style='position:fixed;inset:40px;background:#fff'><button>Confirm</button></div>"
        "<script>setTimeout(()=>document.body.style.overflow='hidden',150)</script>",
        1500,
        {"Confirm"},
        set(),
    ),
    (
        "pop-up inside a clipped box",
        "<div style='height:20px;overflow:hidden'><div style='position:fixed;inset:60px;"
        "background:#fff'><button>Confirm</button></div></div>",
        0,
        {"Confirm"},
        set(),
    ),
    (
        "menu placed outside a static clipped box",
        "<div style='position:relative;height:300px'><div style='height:10px;overflow:hidden'>"
        "<div style='position:absolute;top:100px'><button>Item</button></div></div></div>",
        0,
        {"Item"},
        set(),
    ),
    (
        "link inside a check box label",
        "<label><input type=checkbox> I accept the <a href='#t'>terms</a></label>",
        0,
        {"terms"},
        set(),
    ),
    (
        "drawn switch without a label",
        "<span style='position:relative;display:inline-block;width:40px;height:20px;"
        "background:#ccc'><input type=checkbox aria-label='Dark mode' "
        "style='opacity:0;position:absolute;inset:0;width:100%;height:100%;margin:0'></span>",
        0,
        {"Dark mode"},
        set(),
    ),
    (
        "file field over a drawn button",
        "<div style='position:relative;width:120px;height:30px;background:#ccc'>Upload"
        "<input type=file aria-label='Upload file' "
        "style='opacity:0;position:absolute;inset:0;width:100%;height:100%'></div>",
        0,
        {"Upload file"},
        set(),
    ),
    (
        "hidden traps",
        "<input aria-label='Trap A' style='position:absolute;left:-9999px'>"
        "<input aria-label='Trap B' style='opacity:0'>"
        "<div aria-hidden=true><input aria-label='Trap C'></div>"
        "<div style='height:0;overflow:hidden'><input aria-label='Trap D'></div>"
        "<div style='height:200px;overflow:auto;position:relative'>"
        "<input aria-label='Trap E' style='position:absolute;left:-9999px'></div>"
        "<input aria-label='Real'>",
        0,
        {"Real"},
        {"Trap A", "Trap B", "Trap C", "Trap D", "Trap E"},
    ),
    (
        "carousel, later slide",
        "<div style='width:300px;overflow:hidden'><div style='display:flex;width:900px'>"
        "<a href='#1' style='width:300px'>One</a><a href='#2' style='width:300px'>Two</a>"
        "<a href='#3' style='width:300px'>Three</a></div></div>",
        0,
        {"One", "Two", "Three"},
        set(),
    ),
    (
        "form step waiting at the side",
        "<style>body{overflow-x:hidden}</style><button>Next</button>"
        "<div style='position:absolute;left:2000px;top:0'>"
        "<input aria-label='Later field'></div>",
        0,
        {"Next"},
        {"Later field"},
    ),
    (
        "chat list drawn from the bottom",
        "<div style='height:200px;overflow-y:auto;display:flex;flex-direction:column-reverse'>"
        + "".join(f"<a href='#m{i}' style='flex:0 0 40px'>m{i}</a>" for i in range(20))
        + "</div>",
        0,
        {"m0", "m19"},
        set(),
    ),
    (
        "fixed box inside a moved box",
        "<div style='transform:translateY(0);height:3000px'>"
        "<div style='position:fixed;top:2500px'><button>Deep</button></div></div>",
        0,
        {"Deep"},
        set(),
    ),
    (
        "tall fixed pop-up with its own scroll",
        "<div style='position:fixed;inset:0;overflow:auto;background:#fff'>"
        + FILL
        + "<input aria-label='Last field'></div>",
        0,
        {"Last field"},
        set(),
    ),
    (
        "right-to-left page",
        "<script>document.documentElement.dir='rtl'</script>"
        "<div style='overflow-x:auto;width:400px'><div style='width:1500px'>"
        "<input aria-label='First'><span style='display:inline-block;width:1100px'></span>"
        "<input aria-label='Far'></div></div>",
        0,
        {"First", "Far"},
        set(),
    ),
    (
        "native list under a drawn one",
        "<div style='position:relative;width:120px;height:30px;background:#ccc'>Country"
        "<select aria-label='Country' style='opacity:0;position:absolute;inset:0;"
        "width:100%;height:100%'><option>A<option>B</select></div>",
        0,
        {"Country"},
        set(),
    ),
    (
        "text cut by an inline box",
        "<span style='overflow:hidden'><b style='position:absolute;top:300px'>"
        "<button>Free</button></b></span>",
        0,
        {"Free"},
        set(),
    ),
]


def _setup(session: BrowserSession, html: str, scroll: int) -> PageView:
    def go(ctx: object) -> PageView:
        page = session.page()
        page.set_viewport_size({"width": 1000, "height": 700})
        page.set_content(html)
        page.evaluate("y => scrollTo(0, y)", scroll)
        page.wait_for_timeout(200)
        return reader.read_page(page)

    return session.call(go)


@pytest.mark.browser
@pytest.mark.parametrize(
    ("name", "html", "scroll", "must_list", "must_not_list"),
    LAYOUTS,
    ids=[entry[0] for entry in LAYOUTS],
)
def test_common_layout_visibility(
    session: BrowserSession,
    name: str,
    html: str,
    scroll: int,
    must_list: set[str],
    must_not_list: set[str],
) -> None:
    view = _setup(session, html, scroll)
    got = {e.name.strip() for e in view.elements}
    assert must_list <= got, f"{name}: missing {sorted(must_list - got)}"
    assert not (must_not_list & got), f"{name}: wrongly listed {sorted(must_not_list & got)}"

    # Every drawn or beyond control listed by the walk must still return False from personCanSee;
    # every normal control listed in these layouts must agree with the walk.
    if name in ("drawn switch without a label", "file field over a drawn button",
                "native list under a drawn one"):  # fmt: skip
        for e in view.elements:
            if e.name in must_list:
                assert not session.call(
                    lambda ctx, n=e.n: reader.locate(session.page(), view, n).evaluate(
                        reader.PERSON_CAN_SEE
                    )
                )
    elif name == "carousel, later slide":
        for e in view.elements:
            seen = session.call(
                lambda ctx, n=e.n: reader.locate(session.page(), view, n).evaluate(
                    reader.PERSON_CAN_SEE
                )
            )
            if e.name == "One":
                assert seen is True
            elif e.name in ("Two", "Three"):
                assert seen is False
    else:
        for e in view.elements:
            if e.name in must_list:
                assert (
                    session.call(
                        lambda ctx, n=e.n: reader.locate(session.page(), view, n).evaluate(
                            reader.PERSON_CAN_SEE
                        )
                    )
                    is True
                ), f"{name}: personCanSee disagreed for {e.name!r}"


@pytest.mark.browser
def test_person_can_see_strict_cases(session: BrowserSession) -> None:
    html = (
        "<style>html,body{height:100%;margin:0;overflow:hidden}"
        "main{height:100%;overflow:auto}</style>"
        "<main>"
        "<input id='trans-text' style='opacity:0' aria-label='T1'>"
        "<select id='trans-sel' style='opacity:0' aria-label='T2'><option>A</option></select>"
        "<div style='width:200px;overflow:hidden'><div style='display:flex;width:600px'>"
        "<span style='width:250px;flex:0 0 250px'>x</span>"
        "<input id='side-slide' style='width:200px' aria-label='Slide'></div></div>"
        + FILL
        + "<input id='inner-fold' aria-label='Fold'></main>"
    )

    def check(ctx: object) -> dict[str, bool]:
        page = session.page()
        page.set_viewport_size({"width": 1000, "height": 700})
        page.set_content(html)
        return {
            cid: bool(page.locator(f"#{cid}").evaluate(reader.PERSON_CAN_SEE))
            for cid in ("trans-text", "trans-sel", "side-slide", "inner-fold")
        }

    got = session.call(check)
    assert got == {
        "trans-text": False,
        "trans-sel": False,
        "side-slide": False,
        "inner-fold": True,
    }


@pytest.mark.browser
def test_long_page_diff_uses_now_listed_not_gone(session: BrowserSession) -> None:
    buttons = "".join(
        f"<button style='display:block;height:60px'>Row {i}</button>" for i in range(300)
    )

    def run(ctx: object) -> tuple[PageView, PageView, str]:
        page = session.page()
        page.set_viewport_size({"width": 1000, "height": 700})
        page.set_content(f"<!doctype html><title>Long</title><body>{buttons}</body>")
        before = reader.read_page(page)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        after = reader.read_page(page, since=before)
        return before, after, reader.format_view(after, since=before)

    before, after, diff = session.call(run)
    assert len(before.elements) == 200 and len(after.elements) == 200
    assert "gone:" not in diff
    assert "now listed:" in diff
    assert "Showing 200 of 300 controls. Use query to find others." in diff


def test_short_page_diff_unchanged() -> None:
    els = [
        Element(n=i, role="button", name=f"B{i}", value="", frame="", kind="")
        for i in range(1, 151)
    ]
    before = PageView("e1", "https://example.org/", "Short", els, "hi", 151)
    after = PageView("e1", "https://example.org/", "Short", els, "hi", 151)
    assert "Nothing changed on the page." in reader.format_view(after, since=before)
    assert "Showing" not in reader.format_view(after, since=before)

    after2 = PageView("e1", "https://example.org/", "Short", els[1:], "hi", 151)
    diff = reader.format_view(after2, since=before)
    assert 'gone: [1] button "B1"' in diff
    assert "now listed:" not in diff
    assert "Showing" not in diff


@pytest.mark.browser
def test_captcha_only_counts_fields_and_field_kind_uses_wide_cc(session: BrowserSession) -> None:
    def check(ctx: object) -> tuple[set[str], set[str], str]:
        page = session.page()
        page.set_content(
            "<div class='grecaptcha-badge' id='captcha-wrap'>Protected</div>"
            "<input id='plain' aria-label='Plain'>"
        )
        v1 = reader.read_page(page)
        page.set_content(
            "<input id='captcha-code' aria-label='Verification'>"
            "<input id='cc' autocomplete='billing cc-number' aria-label='Card'>"
        )
        v2 = reader.read_page(page)
        cc_kind = str(page.locator("#cc").evaluate(reader.FIELD_KIND))
        return set(v1.kinds), set(v2.kinds), cc_kind

    k1, k2, cc_kind = session.call(check)
    assert "captcha" not in k1
    assert "captcha" in k2 and "card" in k2
    assert cc_kind == "card"


def test_only_text_lines_prefer_all_words() -> None:
    els = [Element(n=1, role="button", name="Order desk lamp", value="", frame="", kind="")]
    text = "Order confirmed\nDesk area\nOrder desk lamp now\nPlain line"
    view = PageView("e1", "https://example.org/", "Orders", els, text, 2)
    found = reader.only(view, "order lamp")
    assert found.text == "Order desk lamp now"

    partial = reader.only(view, "order missing")
    assert partial.text == "Order confirmed\nOrder desk lamp now"
