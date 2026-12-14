"""A page as numbered elements and its text (ADR-0040 §4).

``reader.js`` runs in every frame. An element keeps its number for as long as it stays on the
page; a new document gets new numbers, never reused, so a number from an old read can only miss
("read it again"), never hit another element. If the script fails on a page, Playwright's
accessibility snapshot is used instead.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Error, Frame, Locator, Page

from spa_core.shared.text import NO_CHANGE_MARK
from spa_core.shared.urls import redact

SCRIPT = (Path(__file__).with_name("reader.js")).read_text(encoding="utf-8")
MAX_ELEMENTS = 200
_SNAPSHOT_LINE = re.compile(r'^\s*- (\w+) "([^"]*)"')
_SNAPSHOT_ROLES = frozenset({
    "button", "link", "textbox", "checkbox", "radio", "combobox", "searchbox", "tab", "switch",
    "menuitem", "option", "slider", "spinbutton",
})  # fmt: skip


class StaleRead(Exception):
    """The number is not on the page any more: ``why`` says how."""

    def __init__(self, n: int, why: str) -> None:
        super().__init__(f"[{n}]: {why}. Read the page again.")
        self.n = n
        self.why = why


@dataclass(frozen=True)
class Element:
    n: int
    role: str
    name: str
    value: str
    frame: str  # "" for the page itself, else the frame's title or address
    kind: str  # "password", "card", "signin", "captcha" or ""
    submit: str = ""  # the name of its form's submit button, if it is in a form
    token: str = ""  # the element's data-spa-n value; "" when read from the snapshot
    frame_index: int = 0
    # From the snapshot only: which of the elements with this role and name it is, and how
    # many there were, so a click finds this one and refuses when the page changed.
    nth: int = 0
    twins: int = 1
    frame_url: str = ""  # the frame's address; "" for the page itself
    match: str = ""  # its HTML name, id and placeholder: searched by a read, never shown
    near: str = field(default="", compare=False)  # the rest of the row or list entry it is in
    off: bool = False  # disabled: the page waits for something before it can be used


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
            if index and not _shown(frame):
                continue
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


def _shown(frame: Frame) -> bool:
    """Whether a frame is drawn on the page. A hidden helper frame's text (a sign-in check
    that failed, "Error 401") made a small model think the whole page had failed (v0.2.0 run)."""
    try:
        box = frame.frame_element().bounding_box()
    except Error:
        return False
    return box is not None and box["width"] >= 2 and box["height"] >= 2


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
    ": /^cc-/.test(e.getAttribute('autocomplete') || '') ? 'card' "
    ": /\\b(username|webauthn|one-time-code)\\b/.test(e.getAttribute('autocomplete') || '') "
    "? 'signin' : ''"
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
    elements = [
        e
        for e in view.elements
        if q in f"{e.role} {e.name} {e.value} {e.match} {e.near}".casefold()
    ]
    lines = [line for line in view.text.splitlines() if q in line.casefold()]
    return PageView(
        view.epoch, view.url, view.title, elements, "\n".join(lines), view.next_n,
        view.payment_fields, view.frame_urls,
    )  # fmt: skip


def locate(page: Page, view: PageView, n: int) -> Locator:
    """The element numbered ``n`` in ``view``; StaleRead when it is gone or never was."""
    el = view.element(n)
    if el is None:
        raise StaleRead(n, "it was never listed, or the page changed")
    if not el.token:  # from the accessibility snapshot
        same = page.get_by_role(el.role, name=el.name, exact=True)  # type: ignore[arg-type]
        if same.count() != el.twins:
            raise StaleRead(n, "the page changed since the read")
        return same.nth(el.nth)
    frames = page.frames
    if el.frame_index >= len(frames):
        raise StaleRead(n, "its frame closed")
    found = frames[el.frame_index].locator(f'[data-spa-n="{el.token}"]')
    if found.count() == 0:
        raise StaleRead(n, "the page changed since the read")
    return found.first


# What lies on top of an element's middle: the element there, the numbered element it belongs
# to, and the box around it (a dialog, a pop-up list or menu) with that box's numbered controls.
ON_TOP = """el => {
  const ATTR = "data-spa-n";
  const r = el.getBoundingClientRect(), st = getComputedStyle(el);
  if (r.width < 1 || r.height < 1 || st.visibility === "hidden" || st.display === "none")
    return { hidden: true };
  const root = el.getRootNode();
  const x = Math.min(Math.max(r.left + r.width / 2, 0), innerWidth - 1);
  const y = Math.min(Math.max(r.top + r.height / 2, 0), innerHeight - 1);
  const top = (root.elementFromPoint ? root : document).elementFromPoint(x, y);
  if (!top || top === el || el.contains(top) || top.contains(el)) return { hidden: false };
  const owner = top.closest("[" + ATTR + "]");
  let box = top.closest('dialog,[role=dialog],[role=alertdialog],[aria-modal="true"],' +
    '[role=listbox],[role=menu],[role=tree],[role=grid]');
  if (!box) {  // else the nearest part of the page on top that holds more than one control
    for (let p = top.parentElement, i = 0; p && i < 8 && !box; p = p.parentElement, i++)
      if (p.querySelectorAll("[" + ATTR + "]").length > 1 && !p.contains(el)) box = p;
  }
  const label = n => (n.getAttribute("aria-label") || n.innerText || "")
    .trim().replace(/\\s+/g, " ").slice(0, 80);
  const kind = box ? (box.getAttribute("role") || box.tagName.toLowerCase()) : "";
  // A box's own label; a dialog without one is named by the start of its text.
  const name = !box ? "" : (box.getAttribute("aria-label") ||
    (/dialog/.test(kind) || box.getAttribute("aria-modal") ? label(box) : "")).slice(0, 60);
  return {
    hidden: false,
    owner: owner && owner !== el ? owner.getAttribute(ATTR) : "",
    text: label(top),
    kind,
    name,
    tokens: box ? [...box.querySelectorAll("[" + ATTR + "]")].slice(0, 12)
      .map(n => n.getAttribute(ATTR)) : [],
  };
}"""
BOXES = {"listbox": "a pop-up list", "menu": "a menu", "tree": "a list", "grid": "a table",
         "alertdialog": "a dialog", "dialog": "a dialog"}  # fmt: skip


def on_top(target: Locator, view: PageView | None) -> str:
    """What covers ``target``, in words and numbers from ``view``; "" when that is unknown."""
    try:
        got = target.evaluate(ON_TOP, timeout=2_000)
    except Error:
        return ""
    if not isinstance(got, dict):
        return ""
    if got.get("hidden"):
        return "It is hidden on the page now."
    by_token = {e.token: e for e in view.elements if e.token} if view else {}
    owner = by_token.get(str(got.get("owner") or ""))
    inside = _distinct(by_token[t] for t in got.get("tokens") or () if t in by_token)
    text = str(got.get("text") or "")
    if not (owner or inside or text):
        return ""
    box = BOXES.get(str(got.get("kind") or ""), "a part of the page")
    name = str(got.get("name") or "")
    titled = f'{box} "{name or text}"' if name or text else box
    listed = "\n".join(line(e) for e in inside)
    if not owner:
        return f"On top of it: {titled}" + (f", with:\n{listed}" if listed else ".")
    out = f"On top of it: {line(owner)}."
    titled = f'{box} "{name}"' if name else box
    return f"{out}\nThat is in {titled}, with:\n{listed}" if listed else out


def _distinct(found: Iterable[Element], most: int = 8) -> list[Element]:
    """A box's controls, each once: a "clickable" part with an empty or already listed name
    is the same control again."""
    out: list[Element] = []
    names: set[str] = set()
    for e in found:
        if e.role == "clickable" and (not e.name or e.name in names):
            continue
        names.add(e.name)
        out.append(e)
    return out[:most]


def line(e: Element) -> str:
    """One element as the model sees it."""
    out = f'[{e.n}] {e.role} "{e.name}"'
    if e.value:
        out += f" = {e.value}"
    if e.near:
        out += f" (beside: {e.near})"
    if e.off:
        out += " (disabled)"
    if e.kind:
        out += f" ({e.kind} field: the user fills this in)"
    if e.frame:
        out += f" (in frame {e.frame})"
    return out


def format_view(view: PageView, since: PageView | None = None) -> str:
    """The page for the model: everything, or what changed since the previous read."""
    head = f"Page: {view.title} - {redact(view.url)}"
    if since is None:
        listed = "\n".join(line(e) for e in view.elements) or "(no elements to act on)"
        return f"{head}\nElements:\n{listed}\nText:\n{view.text}"
    out: list[str] = []
    if view.url != since.url:
        out.append(f"The address is now {redact(view.url)}")
    if view.title != since.title:
        out.append(f'The title is now "{view.title}"')
    old = {e.n: e for e in since.elements}
    new = {e.n: e for e in view.elements}
    out += [f"added: {line(e)}" for n, e in new.items() if n not in old]
    out += [f"gone: {line(e)}" for n, e in old.items() if n not in new]
    out += [f"changed: {line(e)}" for n, e in new.items() if n in old and old[n] != e]
    if view.text != since.text and view.url == since.url:
        added = [line for line in view.text.splitlines() if line not in since.text]
        if added:
            out.append("New text:\n" + "\n".join(added[:40]))
    if not out:
        return f"{head}\n{NO_CHANGE_MARK} on the page."
    if view.url != since.url:  # a new page: list it in full
        return format_view(view)
    return head + "\n" + "\n".join(out)
