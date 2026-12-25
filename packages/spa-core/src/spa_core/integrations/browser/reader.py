"""A page as numbered elements and its text (ADR-0040 §4, ADR-0076).

``reader.js`` runs in every frame. It scans up to 2,000 controls a person can see and shows at
most 200 ranked by query match, open dialog, active form, viewport, then page order. An element
keeps its number for as long as it stays on the page; a new document gets new numbers, never
reused, so a number from an old read can only miss ("read it again"), never hit another element.
If the script fails on a page, Playwright's accessibility snapshot is used instead.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.sync_api import Error, Frame, Locator, Page

from spa_core.shared.text import NO_CHANGE_MARK
from spa_core.shared.urls import redact

SCRIPT = (Path(__file__).with_name("reader.js")).read_text(encoding="utf-8")
_PERSON_CAN_SEE_BODY = SCRIPT.split("// <personCanSee>", 1)[1].split("// </personCanSee>", 1)[0]
PERSON_CAN_SEE = f"el => {{\n{_PERSON_CAN_SEE_BODY}\n  return personCanSee(el);\n}}"
# True only when a checkbox/radio is hidden or clipped itself (or by an ancestor) while one of its
# visible labels is uncovered and can be scrolled into view. Reuses reader.js visibility rules.
CAN_CLICK_VIA_LABEL = (
    f"el => {{\n{_PERSON_CAN_SEE_BODY}\n"
    "  const isSeenNow = (node) => {\n"
    "    if (!node || node.nodeType !== 1) return false;\n"
    "    const pOf = (n) => n.parentElement || "
    "(n.parentNode && n.parentNode.nodeType === 11 ? n.parentNode.host : null);\n"
    "    const chain = [];\n"
    "    for (let anc = pOf(node); anc; anc = pOf(anc)) chain.push(anc);\n"
    "    let state = baseState();\n"
    "    for (let i = chain.length - 1; i >= 0; i--) "
    "state = step(state, chain[i], getComputedStyle(chain[i]));\n"
    "    return seenAs(state, node, getComputedStyle(node), "
    "node.getBoundingClientRect()) === 'seen';\n"
    "  };\n"
    "  if (isSeenNow(el)) return false;\n"
    "  if (!isLabelDrawn(el) || !el.labels || !el.labels.length) return false;\n"
    "  const root = el.getRootNode && el.getRootNode().elementFromPoint "
    "? el.getRootNode() : document;\n"
    "  return Array.from(el.labels).some(l => {\n"
    "    if (!isSeenNow(l)) return false;\n"
    "    let lr = l.getBoundingClientRect();\n"
    "    if (lr.bottom <= 0 || lr.top >= innerHeight || lr.right <= 0 || lr.left >= innerWidth) {\n"
    "      l.scrollIntoView({ block: 'nearest' });\n"
    "      lr = l.getBoundingClientRect();\n"
    "    }\n"
    "    const x = Math.min(Math.max(lr.left + lr.width / 2, 0), innerWidth - 1);\n"
    "    const y = Math.min(Math.max(lr.top + lr.height / 2, 0), innerHeight - 1);\n"
    "    const top = root.elementFromPoint(x, y);\n"
    "    return !!top && (top === l || l.contains(top) || top.contains(l));\n"
    "  });\n"
    "}"
)
MAX_SHOWN = 200
MAX_SCANNED = 2000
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
    autocomplete: str = ""  # the attribute, lower case
    required: bool = False
    invalid: bool = False
    error: str = ""  # the page's own message for this field, at most 160 characters
    input_type: str = ""  # "date", "number", "email", ...
    is_list: bool = False  # a <select>: it takes one of its options, never typed text
    # What the page says, when this one is shown with the user's details hidden (ADR-0077).
    raw: Element | None = field(default=None, compare=False, repr=False)


def as_read(el: Element) -> Element:
    """``el`` as the page has it: to find and judge the control, never to show it."""
    return el.raw or el


@dataclass
class PageView:
    epoch: str
    url: str
    title: str
    elements: list[Element]  # at most MAX_SHOWN: what the model sees
    text: str
    next_n: int = 1
    payment_fields: bool = False
    frame_urls: list[str] = field(default_factory=list)  # every frame's address, for the policy
    all_elements: list[Element] = field(default_factory=list)  # everything scanned
    total_controls: int = 0
    incomplete: bool = False  # more than MAX_SCANNED: not checked to the end
    kinds: set[str] = field(default_factory=set)  # password, card, signin, captcha anywhere
    _by_n: dict[int, Element] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.all_elements and self.elements:
            self.all_elements = list(self.elements)
        if self.total_controls == 0 and self.all_elements:
            self.total_controls = len(self.all_elements)
        if self.payment_fields:
            self.kinds = set(self.kinds) | {"card"}
        elif "card" in self.kinds:
            self.payment_fields = True

    def element(self, n: int) -> Element | None:
        if not self._by_n:
            self._by_n = {e.n: e for e in (self.all_elements or self.elements)}
        return self._by_n.get(n)

    def add_element(self, el: Element) -> None:
        """Append a newly tagged element (such as an unnumbered suggestion item) to this view."""
        if not self._by_n:
            self._by_n = {e.n: e for e in (self.all_elements or self.elements)}
        self.all_elements.append(el)
        self.elements.append(el)
        self.total_controls = len(self.all_elements)
        self._by_n[el.n] = el
        if el.n >= self.next_n:
            self.next_n = el.n + 1


def _rank_key(meta: dict[str, Any], frame_index: int) -> tuple[int, int, int, int, int, int, int]:
    tier = int(meta.get("tier", 2))
    hits = int(meta.get("hits", 0))
    return (
        tier,
        -hits if tier == 1 else 0,
        0 if meta.get("dialog") else 1,
        0 if meta.get("form") else 1,
        0 if meta.get("viewport") else 1,
        frame_index,
        int(meta.get("order", 0)),
    )


def read_page(page: Page, query: str | None = None, since: PageView | None = None) -> PageView:
    """Read the page into a full PageView, passing ``query`` into reader.js so matches are
    ranked into ``elements`` with full details while ``all_elements`` holds every scanned item."""
    start = since.next_n if since else 1
    entries: list[tuple[dict[str, Any], Element]] = []
    texts: list[str] = []
    kinds: set[str] = set()
    incomplete = False
    epoch = ""
    frame_urls = [f.url for f in page.frames[1:]]
    try:
        for index, frame in enumerate(page.frames):
            if index and not _shown(frame):
                continue
            remaining = max(0, MAX_SCANNED - len(entries))
            try:
                got = frame.evaluate(
                    SCRIPT,
                    {
                        "start": start,
                        "max": remaining,
                        "shownMax": MAX_SHOWN,
                        "query": query or "",
                    },
                )
            except Error:
                if index == 0:
                    raise
                continue
            label = "" if index == 0 else (got.get("title") or frame.url)
            epoch = epoch or got["epoch"]
            url = "" if index == 0 else frame.url
            for raw in got["elements"]:
                meta = raw.pop("_rank", None) or {}
                raw["error"] = str(raw.get("error") or "").strip()[:160]
                el = Element(**raw, frame=label, frame_index=index, frame_url=url)
                entries.append((meta, el))
            start = max(start, int(got["next"]))
            kinds.update(str(k) for k in (got.get("kinds") or ()) if k)
            if got.get("payment"):
                kinds.add("card")
            incomplete = incomplete or bool(got.get("incomplete"))
            if got["text"].strip():
                texts.append(got["text"] if index == 0 else f"[frame: {label}]\n{got['text']}")
    except Error:
        view = _from_snapshot(page, start)
        view.frame_urls = frame_urls
        return view
    all_elements = [el for _, el in entries]
    if len(entries) <= MAX_SHOWN:
        shown = list(all_elements)
    else:
        ranked = sorted(
            range(len(entries)),
            key=lambda i: _rank_key(entries[i][0], entries[i][1].frame_index),
        )
        chosen = sorted(
            ranked[:MAX_SHOWN],
            key=lambda i: (entries[i][1].frame_index, int(entries[i][0].get("order", i))),
        )
        shown = [entries[i][1] for i in chosen]
    text = "\n".join(texts)
    return PageView(
        epoch=epoch,
        url=page.url,
        title=page.title(),
        elements=shown,
        text=text,
        next_n=start,
        payment_fields="card" in kinds,
        frame_urls=frame_urls,
        all_elements=all_elements,
        total_controls=len(all_elements),
        incomplete=incomplete,
        kinds=kinds,
    )


def read(page: Page, query: str | None = None, since: PageView | None = None) -> PageView:
    """Read the page: its elements, numbered, and its visible text. ``since`` is the previous
    read of this tab, so new elements get numbers never used before."""
    view = read_page(page, query=query, since=since)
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
    kinds: set[str] = set()
    for role, name, nth in found:
        kind = _field_kind(page, name, nth) if role == "textbox" else ""
        if kind:
            kinds.add(kind)
        elements.append(Element(start, role, name, "", "", kind, nth=nth, twins=seen[(role, name)]))
        start += 1
    return PageView(
        epoch="",
        url=page.url,
        title=page.title(),
        elements=elements[:MAX_SHOWN],
        text=snapshot,
        next_n=start,
        payment_fields="card" in kinds,
        all_elements=elements,
        total_controls=len(elements),
        kinds=kinds,
    )


_PASSWORD_NAME = re.compile(r"pass(word|code)|\bpin\b|كلمة (المرور|السر)", re.IGNORECASE)
FIELD_KIND = (
    "e => e.type === 'password' ? 'password' "
    ": /\\bcc-/.test((e.getAttribute('autocomplete') || '').toLowerCase()) ? 'card' "
    ": /\\b(username|webauthn|one-time-code)\\b/"
    ".test((e.getAttribute('autocomplete') || '').toLowerCase()) ? 'signin' : ''"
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
    """The elements and text lines that match ``query``: words in any order, all words first."""
    words = [w for w in query.casefold().split() if w]
    if not words:
        return view
    source = view.all_elements or view.elements
    all_match: list[Element] = []
    some_match: list[tuple[int, Element]] = []
    for e in source:
        hay = f"{e.role} {e.name} {e.value} {e.match} {e.near}".casefold()
        hits = sum(1 for w in words if w in hay)
        if hits == len(words):
            all_match.append(e)
        elif hits > 0:
            some_match.append((hits, e))
    some_match.sort(key=lambda pair: -pair[0])
    matched = all_match + [e for _, e in some_match]
    raw_lines = view.text.splitlines()
    all_lines = [line for line in raw_lines if all(w in line.casefold() for w in words)]
    lines = all_lines or [line for line in raw_lines if any(w in line.casefold() for w in words)]
    return PageView(
        epoch=view.epoch,
        url=view.url,
        title=view.title,
        elements=matched[:MAX_SHOWN],
        text="\n".join(lines),
        next_n=view.next_n,
        payment_fields=view.payment_fields,
        frame_urls=view.frame_urls,
        all_elements=view.all_elements,
        total_controls=len(matched),
        incomplete=view.incomplete,
        kinds=set(view.kinds),
    )


def locate(page: Page, view: PageView, n: int) -> Locator:
    """The element numbered ``n`` in ``view``; StaleRead when it is gone, never was, or fits
    more than one element."""
    el = view.element(n)
    if el is None:
        raise StaleRead(n, "it was never listed, or the page changed")
    source = view.all_elements or view.elements
    if sum(1 for item in source if item.n == n) > 1:
        raise StaleRead(n, "two elements share this number")
    if not el.token:  # from the accessibility snapshot
        name = as_read(el).name
        same = page.get_by_role(el.role, name=name, exact=True)  # type: ignore[arg-type]
        if same.count() != el.twins:
            raise StaleRead(n, "the page changed since the read")
        return same.nth(el.nth)
    frames = page.frames
    if el.frame_index >= len(frames):
        raise StaleRead(n, "its frame closed")
    selector = f'[data-spa-n="{el.token}"]'
    found = frames[el.frame_index].locator(selector)
    count = found.count()
    if count == 0:
        raise StaleRead(n, "the page changed since the read")
    if count > 1:
        raise StaleRead(n, "two elements share this number")
    for idx, frame in enumerate(frames):
        if idx == el.frame_index:
            continue
        other_count = 0
        with contextlib.suppress(Error):
            other_count = frame.locator(selector).count()
        if other_count > 0:
            raise StaleRead(n, "two elements share this number")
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
# Whether a person can use an element at its middle, once it is in view: "" when so, else "hidden"
# or "covered". Stricter than ``ON_TOP``: a parent that is on top draws something over it.
IN_REACH = """(el, least) => {
  el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
  const r = el.getBoundingClientRect();
  let x = r.left + r.width / 2, y = r.top + r.height / 2, w = r.width, h = r.height;
  const inside = (box, part) => {
    for (let n = part; n; n = n.parentNode || n.host) if (n === box) return true;
    return false;
  };
  const clearLabel = (top) => {  // a click on its label goes to the field
    const label = top.closest("label");
    if (!label || label.control !== el) return false;
    for (let n = top; ; n = n.parentElement) {
      const st = getComputedStyle(n);
      const clear = /^(transparent|rgba\\(.*[,/] *0\\))$/.test(st.backgroundColor);
      if (!clear || st.backgroundImage !== "none") return false;
      if (n === label) return true;
    }
  };
  for (let at = el; ; ) {
    const doc = at.ownerDocument;
    let top = doc.elementFromPoint(x, y);
    while (top && top.shadowRoot) {
      const within = top.shadowRoot.elementFromPoint(x, y);
      if (!within || within === top) break;
      top = within;
    }
    if (!top) return "hidden";
    if (!inside(at, top) && !(at === el && clearLabel(top))) return "covered";
    const win = doc.defaultView;
    if (win === win.parent) break;
    let frame = null;
    try { frame = win.frameElement; } catch (e) { /* a page that may not be asked */ }
    if (!frame) return "hidden";  // what lies over the frame can't be seen from here
    const f = frame.getBoundingClientRect();
    const sx = f.width / (frame.offsetWidth || 1), sy = f.height / (frame.offsetHeight || 1);
    x = f.left + (frame.clientLeft + x) * sx; y = f.top + (frame.clientTop + y) * sy;
    w *= sx; h *= sy; at = frame;
  }
  return w < least || h < least ? "hidden" : "";
}"""
LEAST_PX = 8  # a field smaller than this on the screen is one nobody can see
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
    source = (view.all_elements or view.elements) if view else ()
    by_token = {e.token: e for e in source if e.token}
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
    if e.required:
        out += " (required)"
    if e.invalid:
        out += f" (invalid: {e.error})" if e.error else " (invalid)"
    elif e.error:
        out += f" ({e.error})"
    if e.kind:
        out += f" ({e.kind} field: the user fills this in)"
    if e.frame:
        out += f" (in frame {e.frame})"
    return out


def _count_note(view: PageView) -> str:
    if view.incomplete:
        return (
            f"Showing {len(view.elements)} of more than {MAX_SCANNED} controls "
            "(page too long to check completely). Use query to find others."
        )
    if view.total_controls > len(view.elements):
        return (
            f"Showing {len(view.elements)} of {view.total_controls} controls. "
            "Use query to find others."
        )
    return ""


def format_view(view: PageView, since: PageView | None = None) -> str:
    """The page for the model: everything, or what changed since the previous read."""
    head = f"Page: {view.title} - {redact(view.url)}"
    if since is None:
        listed = "\n".join(line(e) for e in view.elements) or "(no elements to act on)"
        note = _count_note(view)
        count = f"{note}\n" if note else ""
        return f"{head}\n{count}Elements:\n{listed}\nText:\n{view.text}"
    out: list[str] = []
    if view.url != since.url:
        out.append(f"The address is now {redact(view.url)}")
    if view.title != since.title:
        out.append(f'The title is now "{view.title}"')
    old_shown = {e.n: e for e in since.elements}
    new_shown = {e.n: e for e in view.elements}
    old_all = {e.n for e in (since.all_elements or since.elements)}
    new_all = {e.n for e in (view.all_elements or view.elements)}
    out += [f"added: {line(e)}" for n, e in new_shown.items() if n not in old_all]
    out += [f"gone: {line(e)}" for n, e in old_shown.items() if n not in new_all]
    out += [
        f"changed: {line(e)}" for n, e in new_shown.items() if n in old_shown and old_shown[n] != e
    ]
    now_listed = [
        f"now listed: {line(e)}"
        for n, e in new_shown.items()
        if n not in old_shown and n in old_all
    ]
    out += now_listed
    if view.text != since.text and view.url == since.url:
        added = [line for line in view.text.splitlines() if line not in since.text]
        if added:
            out.append("New text:\n" + "\n".join(added[:40]))
    if not out:
        return f"{head}\n{NO_CHANGE_MARK} on the page."
    if view.url != since.url:  # a new page: list it in full
        return format_view(view)
    count_changed = (
        view.total_controls != since.total_controls or view.incomplete != since.incomplete
    )
    if now_listed or count_changed:
        note = _count_note(view)
        if note:
            out.insert(0, note)
    return head + "\n" + "\n".join(out)
