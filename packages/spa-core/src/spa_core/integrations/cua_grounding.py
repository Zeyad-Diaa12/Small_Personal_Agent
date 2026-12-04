"""What SPA knows about a window it has read, so a small model can act on it (ADR-0035).

cua-driver reads a window as Markdown rows such as ``- [54] Button "Seven" [id=num7Button
actions=[invoke]]``, and a diff read (``since``) as ``+``/``~``/``-`` rows. SPA keeps the rows of
each window's latest read so that:

- the model can name a control by its label ("Seven") instead of counting rows;
- each action can say which control it hit, and what changed in the window afterwards.

Pure helpers: no driver calls here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from spa_core.tools.base import ToolFailed

_ROW = re.compile(
    r'\[(?P<n>\d+)\]\s+(?P<role>\S+)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?(?:\s+\[(?P<attrs>.*)\])?\s*$'
)
_TREE_ROW = re.compile(r"^\s*-\s+(?=\[\d+\])")
_DIFF_ROW = re.compile(r"^(?P<mark>[+~-])\s+(?=\[\d+\])")
# A changed row without a number: plain text such as a status line ("~ Text \"Saved\"").
_DIFF_TEXT = re.compile(r'^[+~]\s+(?:Text|StatusBar|Static)\s+"')
# Roles an action means, when one label names several controls (a "Note" tab and a "Note" box).
PRESSED = ("Button", "TabItem", "MenuItem", "ListItem", "CheckBox", "RadioButton", "Hyperlink",
           "SplitButton", "TreeItem")  # fmt: skip
TYPED = ("Edit", "Document", "ComboBox")
_ID = re.compile(r"(?:^|\s)id=(?P<id>[^\s\]]+)")
_ACTIONS = re.compile(r"actions=\[(?P<a>[^\]]*)\]")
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

    @property
    def actionable(self) -> bool:
        return self.enabled and any(a != "text" for a in self.actions)

    def describe(self) -> str:
        if self.name:
            return f'[{self.index}] {self.role} "{self.name}"'
        return f"[{self.index}] {self.role}" + (f" (id {self.ident})" if self.ident else "")


@dataclass
class View:
    """A window's latest read: its snapshot, rows, how it was read, and its screenshot."""

    snapshot: str
    rows: dict[int, Row] = field(default_factory=dict)
    query: str | None = None
    max_elements: int | None = None
    # The screenshot the model last saw of this window (ADR-0035 §4); used once.
    capture_id: str | None = None
    # Its plain text without numbers (a status line), to see what an action changed there.
    texts: tuple[str, ...] = ()


def parse_row(text: str) -> Row | None:
    m = _ROW.search(text)
    if not m:
        return None
    attrs = m["attrs"] or ""
    ident = _ID.search(attrs)
    actions = _ACTIONS.search(attrs)
    return Row(
        index=int(m["n"]),
        role=m["role"],
        name=(m["name"] or "").replace('\\"', '"'),
        ident=ident["id"] if ident else "",
        actions=tuple(a.strip() for a in actions["a"].split(",") if a.strip()) if actions else (),
        enabled="enabled=false" not in attrs,
    )


def parse_tree(text: str) -> dict[int, Row]:
    """The numbered rows of a full window read."""
    rows: dict[int, Row] = {}
    for line in text.splitlines():
        if _TREE_ROW.match(line):
            row = parse_row(line)
            if row is not None:
                rows[row.index] = row
    return rows


def diff_lines(text: str) -> list[str]:
    """The ``+``/``~``/``-`` rows of a diff read, in the driver's order, with new or changed
    plain text (a status line often says what an action did)."""
    return [
        line.strip()
        for line in text.splitlines()
        if _DIFF_ROW.match(line.strip()) or _DIFF_TEXT.match(line.strip())
    ]


_TEXT_ROW = re.compile(r'^\s*-\s+((?:Text|StatusBar|Static)\s+"(?:[^"\\]|\\.)*")')


def texts(tree: str) -> tuple[str, ...]:
    """The plain text rows (no number) of a full window read, such as a status line."""
    return tuple(m[1] for line in tree.splitlines() if (m := _TEXT_ROW.match(line)))


def compare(
    old: dict[int, Row], new: dict[int, Row], old_texts: tuple[str, ...], new_texts: tuple[str, ...]
) -> list[str]:
    """What changed between two full reads of a window whose rows were renumbered, in the diff
    format: controls gone and new (by role and name), and new plain text (ADR-0038)."""

    def key(r: Row) -> tuple[str, str]:
        return r.role, r.name

    before = {key(r) for r in old.values()}
    after = {key(r) for r in new.values()}
    gone = [f"- {r.describe()}" for r in old.values() if key(r) not in after]
    added = [f"+ {r.describe()}" for r in new.values() if key(r) not in before]
    said = [f"~ {t}" for t in new_texts if t not in old_texts]
    return said + gone + added


def apply_diff(rows: dict[int, Row], lines: list[str]) -> dict[int, Row]:
    """Rows after a diff: removed rows first (their numbers are the old read's), then added and
    changed ones, so a row replaced at the same number ends up as the new one."""
    out = dict(rows)
    for line in lines:
        if line.startswith("-"):
            row = parse_row(line)
            if row is not None:
                out.pop(row.index, None)
    for line in lines:
        if line[:1] in "+~":
            row = parse_row(line)
            if row is not None:
                out[row.index] = row
    return out


NO_CHANGE = "Nothing in the window changed"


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


def find_label(rows: dict[int, Row], label: str, prefer: tuple[str, ...] = ()) -> Row:
    """The control a label names: an exact name, then an exact id, then a control whose name or
    id holds all the label's words ("7" finds ``num7Button``), then a name it starts.
    Several matches prefer controls that can be acted on, then the roles the action means
    (``prefer``: a click means the "Note" tab, typing means the "Note" box); still several is an
    error that lists them, and so is none."""
    want = _norm(label)
    if not want:
        raise ToolFailed("label is empty. Give a control's name as the window shows it.")
    words = set(_words(label))
    stages = (
        lambda r: _norm(r.name) == want,
        lambda r: bool(r.ident) and r.ident.casefold() == want,
        lambda r: bool(words) and words <= set(_words(r.name) + _words(r.ident)),
        lambda r: bool(r.name) and _norm(r.name).startswith(want),
    )
    for test in stages:
        hits = [r for r in rows.values() if test(r)]
        if not hits:
            continue
        acting = [r for r in hits if r.actionable] or hits
        if len(acting) > 1 and prefer:
            acting = [r for r in acting if r.role in prefer] or acting
        if len(acting) == 1:
            return acting[0]
        listed = "; ".join(r.describe() for r in acting[:6])
        raise ToolFailed(
            f"Several controls match '{label}': {listed}. Pick one with element_index."
        )
    raise ToolFailed(
        f"No control in this window is labelled '{label}'. Use a name exactly as the window "
        "read shows it in quotes, or element_index."
    )


def few_controls(rows: dict[int, Row]) -> bool:
    return sum(1 for r in rows.values() if r.actionable) <= FEW_CONTROLS
