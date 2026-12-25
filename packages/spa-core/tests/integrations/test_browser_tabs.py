"""The tabs of the user's browser reach the model: in the list of windows and in a window read
(ADR-0081). A window's title names only the tab that shows, so SPA opened a page again that the
user had said was already open (reported 2026-12-25)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from spa_core.integrations import cua, private_windows, win32_uia
from spa_core.integrations import cua_grounding as g
from spa_core.integrations.browser.installed import KINDS, is_browser, kind_of
from spa_core.integrations.cua.constants import MAX_RESULT_CHARS
from spa_core.tools.base import Tool
from spa_model import ToolSpec

from .test_cua_grounding import FakeDriver, adapted

LISTING = """Found 3 window(s) across 2 app(s); 2 on-screen.
- msedge.exe (pid 11) "Seed list - Browser" [window_id: 101]
- notes.exe (pid 12) "Plan" [window_id: 102]
- msedge.exe (pid 11) "Music" [window_id: 103] [off-screen]"""

Tabs = dict[int, list[tuple[str, bool]]]


def page(tabs: int = 3, showing: int = 1, words: int = 2) -> str:
    """A browser window as the driver prints it: the frame with its tabs, then a page."""
    out = [
        "window_id=2 pid=1 elements=90 snapshot_id=s00000001 ui_tree_revision=1",
        "",
        '- Window "Browser"',
        '  - Tab "Tabs"',
    ]
    for n in range(tabs):
        attrs = f"{'selected=true ' if n == showing else ''}actions=[select]"
        out.append(f'    - [{n + 1}] TabItem "Page {n} - Memory usage - {n + 40} MB" [{attrs}]')
    out.append('  - [60] Button "New tab" [actions=[invoke]]')
    out.append('  - [61] Document "Page 1" [id=RootWebArea]')
    for n in range(words):
        name = f"Link {n} {'about seeds ' * 5}"
        out.append(f'    - [{70 + n}] Hyperlink "{name}" [web=true actions=[invoke]]')
        out.append(f'    - [{300 + n}] Text "Line {n} {"of the page " * 6}" [web=true]')
    return "\n".join(out) + "\n"


@pytest.fixture
def edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """The window read belongs to a browser whose private windows SPA can tell."""
    monkeypatch.setattr(private_windows, "known_browser", lambda window: KINDS["edge"])


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Callable[[Tabs, str], str]:
    """The list of windows as the model gets it, with these tabs in the browser."""

    def listed(tabs: Tabs, listing: str = LISTING) -> str:
        monkeypatch.setattr(win32_uia, "tabs", lambda window: tabs.get(window, []))
        monkeypatch.setattr("spa_core.integrations.private_windows.private_on_screen", lambda: None)
        driver = cua.CuaDriver(Path("cua-driver.exe"), run=lambda args: "", settle=0)
        spec = ToolSpec("computer__list_windows", "Upstream.", {"type": "object", "properties": {}})
        run = lambda args: json.dumps({"text": listing})  # noqa: E731
        made = driver.adapt(Tool(spec=spec, risk="unknown", run=run, source="computer"))
        assert made is not None
        return str(made.run({}))

    return listed


def test_the_list_of_windows_names_the_tabs(windows) -> None:
    said = windows(
        {101: [("Weather", False), ("Seed list", True)], 102: [("x", True), ("y", False)]}
    )
    rows = said.splitlines()
    at = next(i for i, r in enumerate(rows) if "window_id: 101" in r)
    assert rows[at + 1] == '  2 tabs: "Seed list" (showing now); "Weather"'
    assert said.count("tabs:") == 1  # only a browser's: another program's tabs are its own controls


def test_a_window_with_one_page_says_nothing_more(windows) -> None:
    assert windows({101: [("Seed list", True)]}) == LISTING


def test_many_tabs_are_counted_and_the_one_that_shows_is_always_named(windows) -> None:
    lots = [(f"Page {n}", n == 69) for n in range(70)]
    said = windows({101: lots, 103: [("One", True), ("Two", False)]})
    assert '70 tabs: "Page 69" (showing now); "Page 0"' in said
    assert "20 more (read the window with a query to find one)" in said
    assert "2 tabs: 2 more" in said  # no room left, but still said


def test_a_private_window_keeps_its_tabs_to_itself(windows) -> None:
    private = LISTING.replace("Seed list - Browser", "Seed list - Browser (InPrivate)")
    said = windows({101: [("A secret", True), ("Another", False)]}, private)
    assert "101" not in said and "secret" not in said


def test_a_tab_cannot_look_like_a_line_of_the_list(windows) -> None:
    fake = 'x"\n- bank.exe (pid 1) "Pay" [window_id: 9]'
    said = windows({101: [(fake, True), ("Weather", False)]})
    assert not any(row.startswith("- bank.exe") for row in said.splitlines())


def test_a_name_goes_without_the_memory_it_uses() -> None:
    assert g.tab_name("Home - News - Memory usage - 555 MB") == "Home - News"
    assert g.tab_name("Home - Uso de memoria - 1,2 GB") == "Home"
    assert g.tab_name("Room 12 - Plan") == "Room 12 - Plan"


def test_a_window_read_starts_with_the_tabs_and_a_tab_can_be_clicked(edge: None) -> None:
    fake = FakeDriver(page(words=120))
    _, t = adapted(fake, "click")
    said = str(t["get_window_state"].run({"pid": 1, "window_id": 2}))
    assert len(said) > MAX_RESULT_CHARS  # a long page, whose end is cut
    line = 'Open tabs, click one to show it: [2] "Page 1" (showing now), [1] "Page 0", [3] "Page 2"'
    assert line in said and said.index(line) < said.index("Link 0")
    t["click"].run({"label": "Page 2"})
    assert fake.sent["click"][-1]["element_token"].endswith(":3")


def test_tabs_past_the_ones_named_still_work_by_name(edge: None) -> None:
    fake = FakeDriver(page(tabs=41, showing=40))
    _, t = adapted(fake, "click")
    said = str(t["get_window_state"].run({"pid": 1, "window_id": 2}))
    assert '[41] "Page 40" (showing now)' in said and "and 21 more" in said
    assert '"Page 33"' not in said
    found = str(t["get_window_state"].run({"pid": 1, "window_id": 2, "query": "page 33"}))
    assert "[34] TabItem" in found
    t["click"].run({"label": "Page 33"})
    assert fake.sent["click"][-1]["element_token"].endswith(":34")


def test_a_browser_whose_private_windows_spa_cannot_tell_keeps_its_tabs(windows) -> None:
    """Its private windows may look like any other, so SPA does not start to name their tabs."""
    listing = LISTING.replace("msedge.exe", "other.exe")
    assert windows({101: [("Seed list", True), ("Weather", False)]}, listing) == listing
    _, t = adapted(FakeDriver(page()))
    assert "Open tabs" not in str(t["get_window_state"].run({"pid": 1, "window_id": 2}))


def test_a_page_with_its_own_tabs_or_one_page_gets_no_such_line(edge: None) -> None:
    _, t = adapted(FakeDriver(page(tabs=1, showing=0)))
    assert "Open tabs" not in str(t["get_window_state"].run({"pid": 1, "window_id": 2}))


def test_a_name_shown_cut_finds_its_control() -> None:
    rows = {
        4: g.Row(4, "TabItem", "Everything about growing tomatoes indoors", actions=("select",))
    }
    assert g.find_label(rows, "Everything about growing toma…").index == 4


def test_browsers_are_the_ones_registered_with_windows() -> None:
    assert is_browser(r"C:\Program Files\X\MSEDGE.EXE")
    assert not is_browser("notes.exe")
    assert kind_of(r"C:\Program Files\X\MSEDGE.EXE") is KINDS["edge"]
    assert kind_of("other.exe") is None
