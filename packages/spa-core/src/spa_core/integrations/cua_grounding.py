"""What SPA knows about a window it has read, so a small model can act on it (ADR-0035).

SPA keeps the controls of each window's latest read (``cua.scene`` builds them, ADR-0069) so that:

- the model can name a control by its label ("Seven") instead of counting rows;
- each action can say which control it hit, and what changed in the window afterwards.

Pure helpers: no driver calls here.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any
from weakref import ReferenceType

from spa_model import Image

from spa_core.shared.text import NO_CHANGE_MARK
from spa_core.shared.urls import redact_text
from spa_core.tools.base import ToolFailed

# Roles an action means, when one label names several controls (a "Note" tab and a "Note" box).
PRESSED = ("Button", "TabItem", "MenuItem", "ListItem", "CheckBox", "RadioButton", "Hyperlink",
           "SplitButton", "TreeItem")  # fmt: skip
TYPED = ("Edit", "Document", "ComboBox")
# Roles that never take text: clicking one does not put the cursor anywhere.
NOT_TYPED = (
    "Text", "Button", "SplitButton", "Image", "Hyperlink", "TitleBar", "MenuItem", "MenuBar",
    "TabItem", "CheckBox", "RadioButton", "ToolBar", "ScrollBar", "Slider", "StatusBar",
)  # fmt: skip
# Roles a click does not press at all.
NOT_PRESSED = ("TitleBar", "Window", "Document", "ScrollBar", "StatusBar", "Pane", "ToolBar")
WEB_ROOT = "RootWebArea"  # a whole web page: a Document, but not a text field
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
MAX_REPORT_LINES, MAX_REPORT_CHARS = 12, 1_200
# A read with this many controls or fewer is probably a surface the tree can't describe
# (a canvas, a game, a custom-drawn app).
FEW_CONTROLS = 3


@dataclass(frozen=True)
class Row:
    index: int
    role: str
    name: str = ""
    ident: str = ""
    actions: tuple[str, ...] = ()
    enabled: bool = True
    password: bool = False
    depth: int = -1  # how deep it sits in the tree; -1 when a diff row did not say
    value: str | None = None  # a field's text, "" when empty; None when it does not show it
    selected: bool = False  # the open tab, the chosen list row
    web: bool = False  # part of a web page or a web-based app, not of the window around it
    frame: tuple[int, int, int, int] | None = None  # x, y, width, height in the window
    # The number the model sees. It stays with this control across reads and is never given to
    # another one (ADR-0069); ``index`` is the driver's, and changes with every read.
    ref: int = -1
    modal: bool | None = None  # absent on drivers that only report a window role

    @property
    def field(self) -> bool:
        """Whether text can be typed into it."""
        return self.role in TYPED and self.ident != WEB_ROOT

    @property
    def actionable(self) -> bool:
        return self.enabled and any(a != "text" for a in self.actions)

    def describe(self) -> str:
        head = f"[{self.ref if self.ref >= 0 else self.index}] {self.role}"
        if self.name:
            return f"{head} {quote(self.name)}"
        return head + (f" (id {self.ident})" if self.ident else "")


@dataclass
class View:
    """A window's latest read: its snapshot, rows, how it was read, and its screenshot."""

    snapshot: str
    rows: dict[int, Row] = field(default_factory=dict)  # controls, by the driver's number
    nodes: list[Row] = field(default_factory=list)  # with the containers, in the window's order
    next_ref: int = 0
    # The window as it was when the dialog that is open now appeared, to judge what it did.
    behind: list[Row] | None = None
    # The screenshot the model last saw of this window (ADR-0035 §4); used once.
    capture_id: str | None = None
    scale: float = 1.0  # that screenshot's size against the window's
    # Numbers that fell past the first 6,000-char piece (prioritized in label-miss lists).
    past_cut: frozenset[int] = field(default_factory=frozenset)
    # Some drivers expose this only in structured elements, not the printed tree.
    has_password: bool = False
    partial: bool = False  # the window holds more than the driver returned
    frame_only: bool = False  # the web document itself is not accessible
    needs_read: bool = False  # a handoff invalidated the controls and any screenshot
    choice_opener: Row | None = None
    choice_refs: frozenset[int] = frozenset()
    delivered: ReferenceType[Image] | None = None

    def choices(self) -> list[Row]:
        return [r for r in self.rows.values() if r.ref in self.choice_refs]

    def numbered(self, ref: int) -> Row | None:
        """The control with the number the model gave, if the window still has it."""
        return next((r for r in self.rows.values() if (r.ref if r.ref >= 0 else r.index) == ref),
                    None)  # fmt: skip


def quote(text: str, limit: int = 120) -> str:
    """App text on one line in quotes, so it can never look like a row of its own."""
    flat = text.replace("\\", "\\\\").replace('"', '\\"')
    flat = flat.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
    return f'"{flat[:limit]}…"' if len(flat) > limit else f'"{flat}"'


def has_password(rows: dict[int, Row], structured: dict[str, Any]) -> bool:
    return any(r.password for r in rows.values()) or any(
        isinstance(el, dict) and el.get("is_password") is True
        for el in (structured.get("elements") or ())
    )


def frame_of(row: Row, elements: list[Any]) -> dict[str, float] | None:
    """The screen rectangle the driver gives for ``row``, when it is certainly the same one:
    the same number, role and name, or the only element with that role and name."""

    def same(e: dict[str, Any]) -> bool:
        label = str(e.get("label") or "")
        return e.get("role") == row.role and redact_text(label) == row.name

    like = [e for e in elements if isinstance(e, dict) and same(e)]
    hit = [e for e in like if e.get("element_index") == row.index] or like
    frame = hit[0].get("frame") if len(hit) == 1 else None
    if not isinstance(frame, dict) or not (frame.get("w", 0) > 0 and frame.get("h", 0) > 0):
        return None
    return frame


def fields(rows: dict[int, Row]) -> list[Row]:
    """The text fields SPA may type into: never a password, and in a web-based app only its own,
    not the address bar of the window around it."""
    web = any(r.web for r in rows.values())
    return [
        r for r in rows.values() if r.field and r.enabled and not r.password and (r.web or not web)
    ]


def field_inside(rows: dict[int, Row], box: Row) -> Row | None:
    """The first text field inside a named group: many forms name the group, not the field. A
    field with no name right after its label counts too (a diff row does not say its depth)."""
    after = rows.get(box.index + 1)
    if after is not None and not after.name and after in fields(rows):
        return after
    if box.depth < 0:
        return None
    for index in sorted(i for i in rows if i > box.index):
        row = rows[index]
        if row.depth <= box.depth:
            return None
        if row.field and row.enabled and not row.password:
            return row
    return None


def filled_in(rows: dict[int, Row]) -> list[tuple[str, str]]:
    """Each field that shows its text, as (what it is called, its text). A field with no name
    goes by the label just before it."""
    out = []
    for row in fields(rows):
        if row.value is None:
            continue
        before = rows.get(row.index - 1)
        out.append((row.name or (before.name if before else "") or row.describe(), row.value))
    return out


def listed(rows: list[Row], most: int = 8) -> str:
    return ", ".join(f"'{r.name}'" if r.name else r.describe() for r in rows[:most])


def about(row: Row, label: str) -> bool:
    """Whether a control's own name has anything to do with the label the model gave."""
    return bool(set(_words(label)) & set(_words(row.name) + _words(row.ident)))


NO_CHANGE = f"{NO_CHANGE_MARK} in the window"


# What some browsers add to the name of a tab: a word or two in the user's language and a size,
# which changes all the time.
_TAB_MEMORY = re.compile(r" - [^-]{1,40} - [\d.,\u0660-\u0669]+\s?\w{1,3}$")


def tab_name(name: str) -> str:
    """A browser tab's name without how much memory it uses."""
    return _TAB_MEMORY.sub("", name)


def report(lines: list[str]) -> str:
    """What changed, for the model: at most a dozen rows."""
    if not lines:
        return (
            f"{NO_CHANGE} that SPA can see. If the window is still updating, read it again in a "
            "moment."
        )
    shown = lines[:MAX_REPORT_LINES]
    more = len(lines) - len(shown)
    text = "Window now (+ new, ~ changed, - gone):\n" + "\n".join(shown)
    if more:
        text += f"\n... and {more} more changes; read the window to see them all."
    return text[:MAX_REPORT_CHARS]


def _norm(text: str) -> str:
    return " ".join(text.strip().strip("\"'").split()).casefold()


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORDS.findall(text)]


def _miss_candidates(
    rows: dict[int, Row],
    want: str,
    words: set[str],
    prefer: tuple[str, ...],
    past_cut: Collection[int],
) -> list[Row]:
    """Up to 12 actionable candidates: similar names first, then past-cut controls, then rest."""
    pool = [r for r in rows.values() if r.actionable and (not prefer or r.role in prefer)]
    if not pool:
        pool = [r for r in rows.values() if r.actionable]
    cut_set = set(past_cut)

    def key(r: Row) -> tuple[int, int, float, int]:
        r_words = set(_words(r.name) + _words(r.ident))
        overlap = len(words & r_words)
        ratio = difflib.SequenceMatcher(None, want, _norm(r.name or r.ident)).ratio()
        if overlap > 0 or ratio >= 0.4:
            tier = 0
        elif r.ref in cut_set:
            tier = 1
        else:
            tier = 2
        return (tier, -overlap, -ratio, r.index)

    return sorted(pool, key=key)[:12]


_DIGIT_NAMES = {
    str(i): name
    for i, name in enumerate(
        ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    )
}


def resolve_label(
    rows: dict[int, Row],
    label: str,
    prefer: tuple[str, ...] = (),
    *,
    past_cut: Collection[int] = (),
    vision: bool = False,
    whole_words: bool = False,
) -> tuple[Row, str]:
    """Resolve ``label`` to a control row and an optional note about other same-name controls.
    ``whole_words``: "To" must not mean "Topic"."""
    # SPA shows a long name cut, with "…" at its end.
    clean = label.strip().strip("\"'").removesuffix("…")
    want = _norm(clean)
    if not want:
        raise ToolFailed(
            "label is empty. Give a control's name as the window shows it.", kind="INVALID_ARGS"
        )
    words = set(_words(clean))
    stages = (
        # A tab goes by the name SPA lists: a page and its own tab have the same one.
        lambda r: want in (_norm(r.name), _norm(tab_name(r.name)) if r.role == "TabItem" else ""),
        lambda r: bool(r.ident) and r.ident.casefold() == want,
        lambda r: r.role == "Button" and _DIGIT_NAMES.get(want) == _norm(r.name),
        lambda r: bool(words) and words <= set(_words(r.name) + _words(r.ident)),
        lambda r: (
            not whole_words
            and not want.isdecimal()
            and bool(r.name)
            and _norm(r.name).startswith(want)
        ),
    )
    for test in stages:
        hits = [r for r in rows.values() if test(r)]
        if not hits:
            continue
        acting = [r for r in hits if r.actionable] or hits
        narrowed = acting
        if len(acting) > 1 and prefer:
            narrowed = [r for r in acting if r.role in prefer] or acting
        if len(narrowed) == 1:
            chosen = narrowed[0]
            note = ""
            if len(hits) > 1:
                others = [r for r in hits if r.index != chosen.index][:4]
                if others:
                    also = "; ".join(r.describe() for r in others)
                    note = f" Other controls with this name: {also}."
            return chosen, note
        listed = "; ".join(r.describe() for r in narrowed[:6])
        raise ToolFailed(
            f"Several controls match '{clean}': {listed}. Pick one with element_index.",
            kind="INVALID_ARGS",
            target=clean,
        )
    candidates = _miss_candidates(rows, want, words, prefer, past_cut)
    vis = ", or look with include_screenshot: true" if vision else ""
    if candidates:
        listed = "; ".join(r.describe() for r in candidates)
        raise ToolFailed(
            f"No control in this window is labelled '{clean}'. "
            f"Controls here you can click: {listed}. "
            f"Use one of these names or its number as element_index{vis}.",
            kind="NOT_FOUND",
            target=clean,
        )
    raise ToolFailed(
        f"No control in this window is labelled '{clean}'. "
        f"Use a name as the window read shows it or its number as element_index{vis}.",
        kind="NOT_FOUND",
        target=clean,
    )


def find_label(
    rows: dict[int, Row],
    label: str,
    prefer: tuple[str, ...] = (),
    *,
    past_cut: Collection[int] = (),
    vision: bool = False,
) -> Row:
    """The control a label names (see ``resolve_label``)."""
    return resolve_label(rows, label, prefer, past_cut=past_cut, vision=vision)[0]


def few_controls(rows: dict[int, Row]) -> bool:
    return sum(1 for r in rows.values() if r.actionable) <= FEW_CONTROLS
