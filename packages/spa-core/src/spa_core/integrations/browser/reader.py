"""A page as numbered elements and its text (ADR-0040 §4).

``reader.js`` runs in every frame. An element keeps its number for as long as it stays on the
page; a new document gets new numbers, never reused, so a number from an old read can only miss
("read it again"), never hit another element. If the script fails on a page, Playwright's
accessibility snapshot is used instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Error, Locator, Page

SCRIPT = (Path(__file__).with_name("reader.js")).read_text(encoding="utf-8")
MAX_ELEMENTS = 200
_SNAPSHOT_LINE = re.compile(r'^\s*- (\w+) "([^"]*)"')
_SNAPSHOT_ROLES = frozenset({
    "button", "link", "textbox", "checkbox", "radio", "combobox", "searchbox", "tab", "switch",
    "menuitem", "option", "slider", "spinbutton",
})  # fmt: skip


class StaleRead(Exception):
    """The number is not on the page any more."""


@dataclass(frozen=True)
class Element:
    n: int
    role: str
    name: str
    value: str
    frame: str  # "" for the page itself, else the frame's title or address
    kind: str  # "password", "card", "captcha" or ""
    submit: str = ""  # the name of its form's submit button, if it is in a form
    token: str = ""  # the element's data-spa-n value; "" when read from the snapshot
    frame_index: int = 0
    # From the snapshot only: which of the elements with this role and name it is, and how
    # many there were, so a click finds this one and refuses when the page changed.
    nth: int = 0
    twins: int = 1
    frame_url: str = ""  # the frame's address; "" for the page itself


@dataclass
class PageView:
    epoch: str
    url: str
    title: str
    elements: list[Element]
    text: str
    next_n: int = 1
    payment_fields: bool = False
    frame_urls: list[str] = field(default_factory=list)  # every frame's address, for the policy
    _by_n: dict[int, Element] = field(default_factory=dict, repr=False, compare=False)

    def element(self, n: int) -> Element | None:
        if not self._by_n:
            self._by_n = {e.n: e for e in self.elements}
        return self._by_n.get(n)


def read(page: Page, query: str | None = None, since: PageView | None = None) -> PageView:
    """Read the page: its elements, numbered, and its visible text. ``since`` is the previous
    read of this tab, so new elements get numbers never used before."""
    start = since.next_n if since else 1
    elements: list[Element] = []
    texts: list[str] = []
    payment = False
    epoch = ""
    frame_urls = [f.url for f in page.frames[1:]]
    try:
        for index, frame in enumerate(page.frames):
            try:
                got = frame.evaluate(SCRIPT, {"start": start, "max": MAX_ELEMENTS - len(elements)})
            except Error:
                if index == 0:
                    raise
                continue
            label = "" if index == 0 else (got.get("title") or frame.url)
            epoch = epoch or got["epoch"]
            url = "" if index == 0 else frame.url
            for e in got["elements"]:
                elements.append(Element(**e, frame=label, frame_index=index, frame_url=url))
            start = max(start, int(got["next"]))
            payment = payment or bool(got["payment"])
            if got["text"].strip():
                texts.append(got["text"] if index == 0 else f"[frame: {label}]\n{got['text']}")
    except Error:
        view = _from_snapshot(page, start)
        view.frame_urls = frame_urls
        return view
    text = "\n".join(texts)
    view = PageView(epoch, page.url, page.title(), elements, text, start, payment, frame_urls)
    return only(view, query) if query else view


def _from_snapshot(page: Page, start: int) -> PageView:
    """The accessibility snapshot, numbered, when the reader script fails on a page."""
    snapshot = page.locator("body").aria_snapshot()
    found: list[tuple[str, str, int]] = []
    seen: dict[tuple[str, str], int] = {}
    for line in snapshot.splitlines():
        m = _SNAPSHOT_LINE.match(line)
        if m and m.group(1) in _SNAPSHOT_ROLES:
            key = (m.group(1), m.group(2))
            found.append((*key, seen.get(key, 0)))
            seen[key] = seen.get(key, 0) + 1
    elements = []
    for role, name, nth in found:
        kind = _field_kind(page, name, nth) if role == "textbox" else ""
        elements.append(Element(start, role, name, "", "", kind, nth=nth, twins=seen[(role, name)]))
        start += 1
    return PageView("", page.url, page.title(), elements, snapshot, start)


_PASSWORD_NAME = re.compile(r"pass(word|code)|\bpin\b|كلمة (المرور|السر)", re.IGNORECASE)
FIELD_KIND = (
    "e => e.type === 'password' ? 'password' "
    ": /^cc-/.test(e.getAttribute('autocomplete') || '') ? 'card' : ''"
)


def _field_kind(page: Page, name: str, nth: int) -> str:
    """The snapshot does not say a text box is a password field: ask the field, and fall back
    to its name when that fails."""
    try:
        got = page.get_by_role("textbox", name=name, exact=True).nth(nth).evaluate(FIELD_KIND)
        return str(got or "")
    except Error:
        return "password" if _PASSWORD_NAME.search(name) else ""


def only(view: PageView, query: str) -> PageView:
    """The elements and text lines that mention ``query``."""
    q = query.casefold()
    elements = [e for e in view.elements if q in f"{e.role} {e.name} {e.value}".casefold()]
    lines = [line for line in view.text.splitlines() if q in line.casefold()]
    return PageView(
        view.epoch, view.url, view.title, elements, "\n".join(lines), view.next_n,
        view.payment_fields, view.frame_urls,
    )  # fmt: skip


def locate(page: Page, view: PageView, n: int) -> Locator:
    """The element numbered ``n`` in ``view``; StaleRead when it is gone or never was."""
    el = view.element(n)
    if el is None:
        raise StaleRead(f"There is no [{n}] on the page now. Read the page again.")
    if not el.token:  # from the accessibility snapshot
        same = page.get_by_role(el.role, name=el.name, exact=True)  # type: ignore[arg-type]
        if same.count() != el.twins:
            raise StaleRead(f"[{n}] may not be the same element now. Read the page again.")
        return same.nth(el.nth)
    frames = page.frames
    if el.frame_index >= len(frames):
        raise StaleRead(f"[{n}] was in a frame that closed. Read the page again.")
    found = frames[el.frame_index].locator(f'[data-spa-n="{el.token}"]')
    if found.count() == 0:
        raise StaleRead(f"[{n}] is not on the page any more. Read the page again.")
    return found.first


def _line(e: Element) -> str:
    line = f'[{e.n}] {e.role} "{e.name}"'
    if e.value:
        line += f" = {e.value}"
    if e.kind:
        line += f" ({e.kind} field: the user fills this in)"
    if e.frame:
        line += f" (in frame {e.frame})"
    return line


def format_view(view: PageView, since: PageView | None = None) -> str:
    """The page for the model: everything, or what changed since the previous read."""
    head = f"Page: {view.title} - {view.url}"
    if since is None:
        listed = "\n".join(_line(e) for e in view.elements) or "(no elements to act on)"
        return f"{head}\nElements:\n{listed}\nText:\n{view.text}"
    out: list[str] = []
    if view.url != since.url:
        out.append(f"The address is now {view.url}")
    if view.title != since.title:
        out.append(f'The title is now "{view.title}"')
    old = {e.n: e for e in since.elements}
    new = {e.n: e for e in view.elements}
    out += [f"added: {_line(e)}" for n, e in new.items() if n not in old]
    out += [f"gone: {_line(e)}" for n, e in old.items() if n not in new]
    out += [f"changed: {_line(e)}" for n, e in new.items() if n in old and old[n] != e]
    if view.text != since.text and view.url == since.url:
        added = [line for line in view.text.splitlines() if line not in since.text]
        if added:
            out.append("New text:\n" + "\n".join(added[:40]))
    if not out:
        return f"{head}\nNothing on the page changed."
    if view.url != since.url:  # a new page: list it in full
        return format_view(view)
    return head + "\n" + "\n".join(out)
