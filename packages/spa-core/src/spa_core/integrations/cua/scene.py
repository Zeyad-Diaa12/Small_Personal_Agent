"""A window as SPA knows it: read from the driver's structured data, never from text an app wrote
(ADR-0069).

``get_window_state`` answers twice: ``elements`` and ``observations`` (each control and each named
container with its role, name, value and state as data) and a printed tree. The printed tree is
the only place that says which container comes before which control, but it prints names and field
text as they are, so a message that contains a line like ``- [9] Button "Send"`` looks exactly
like a control. So every name, value and state here comes from the structured data, and the tree
is only asked one question: what comes next, the next control or the next container. Text inside
a field is skipped by its known length.

Pure helpers: no driver calls here.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

from spa_core.integrations.cua_grounding import (
    TYPED,
    WEB_ROOT,
    Row,
    fields,
    listed,
    quote,
    tab_name,
)
from spa_core.shared import page_signals
from spa_core.shared.text import fuzzy_score
from spa_core.shared.urls import redact_text

# Containers that cover what is behind them when a page opens one.
DIALOGS = ("Window", "Dialog")
# Plain text without a number, such as a status line.
PLAIN = ("Text", "StatusBar", "Static")
# Containers that may take typing themselves: a box for names or tags is often only a group.
BOXES = ("Group", "Custom", "Pane")
FRAME = ("TitleBar", "ScrollBar")
TICKED = ("CheckBox", "RadioButton")
LISTS = ("List", "Tree", "Table", "DataGrid")
MAX_VALUE = 160
# More neighbours of one kind than this are one line: a toolbar or a long list would otherwise
# push the form the user wants out of the model's sight.
MAX_ALIKE, SHOWN_ALIKE = 10, 4
MAX_TABS, MAX_TAB_NAME = 20, 48  # open tabs named in one read, and letters of each
# Where a dialog's contents end: the driver leaves out boxes without a name, so a control after
# a dialog looked like part of it (2026-12-14). Never printed, never pressed.
END = "(end)"
_IDENT = re.compile(r"(?:^|\s|\[)id=([^\s\]]+)")


def read_nodes(structured: dict[str, Any], text: str) -> list[Row]:
    """Every control and named container of a window read, in the window's order. A container has
    a negative number: it cannot be pressed, only looked into."""
    elements = [e for e in structured.get("elements") or () if isinstance(e, dict)]
    boxes = [o for o in structured.get("observations") or () if isinstance(o, dict)]
    order = _order(elements, boxes, text)
    nodes: list[Row] = []
    for kind, at, ident in order:
        if kind == "element":
            nodes.append(_row(elements[at], ident))
        else:
            box = boxes[at]
            nodes.append(
                Row(
                    index=-(at + 1),
                    role=str(box.get("role") or ""),
                    name=redact_text(str(box.get("label") or "")),
                    ident=ident,
                    depth=int(box.get("depth") or 0),
                    web=bool(box.get("in_web_content")),
                    enabled=box.get("enabled") is not False,
                    password=box.get("is_password") is True,
                    modal=_modal(box),
                )
            )
    if any(n.web for n in nodes):
        # The page itself is a Document too, but it is not a text field.
        nodes = [
            replace(n, ident=WEB_ROOT) if n.role == "Document" and not n.web else n for n in nodes
        ]
    return nodes


def _modal(node: dict[str, Any]) -> bool | None:
    value = node.get("is_modal", node.get("modal"))
    return value if isinstance(value, bool) else None


def _row(el: dict[str, Any], ident: str) -> Row:
    role, actions = str(el.get("role") or ""), tuple(str(a) for a in el.get("actions") or ())
    password = el.get("is_password") is True
    value = el.get("value")
    shown = None
    if role in TYPED and not password:
        # The driver leaves out an empty value; "set_value" says the field has one to read.
        shown = (
            redact_text(str(value).replace("\r\n", "\n"))
            if value is not None
            else ""
            if "set_value" in actions
            else None
        )
    return Row(
        index=int(el.get("element_index", -1)),
        role=role,
        name=redact_text(str(el.get("label") or "")),
        ident=ident,
        actions=actions,
        enabled=el.get("enabled") is not False,
        password=password,
        depth=int(el.get("depth") or 0),
        value=shown,
        selected=el.get("selected") is True,
        web=bool(el.get("in_web_content")),
        frame=_frame(el.get("frame")),
        modal=_modal(el),
    )


def _frame(raw: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(raw, dict):
        return None
    try:
        return int(raw["x"]), int(raw["y"]), int(raw["w"]), int(raw["h"])
    except (KeyError, TypeError, ValueError):
        return None


def _order(
    elements: list[dict[str, Any]], boxes: list[dict[str, Any]], text: str
) -> list[tuple[str, int, str]]:
    """The two lists merged into the window's order: (kind, position in its list, ident).

    Both lists already come in the window's order, so only the merge is asked of the printed
    tree, and a line counts only when it is exactly the next one expected."""
    out: list[tuple[str, int, str]] = []
    text = text.replace("\r\n", "\n")
    e = b = at = 0
    while e < len(elements) or b < len(boxes):
        el = _line(text, at, elements[e], numbered=True) if e < len(elements) else None
        box = _line(text, at, boxes[b], numbered=False) if b < len(boxes) else None
        if el is not None and (box is None or el[0] <= box[0]):
            out.append(("element", e, el[2]))
            at, e = el[1], e + 1
        elif box is not None:
            out.append(("box", b, box[2]))
            at, b = box[1], b + 1
        elif e < len(elements):  # a tree that does not match: keep the control, by its number
            out.append(("element", e, ""))
            e += 1
        else:
            out.append(("box", b, ""))
            b += 1
    return out


def _line(
    text: str, at: int, node: dict[str, Any], *, numbered: bool
) -> tuple[int, int, str] | None:
    """Where the printed line of ``node`` starts and ends at or after ``at``, and its id."""
    label = str(node.get("label") or "").replace("\r\n", "\n")
    number = f"[{node.get('element_index')}] " if numbered else ""
    head = f"{'  ' * int(node.get('depth') or 0)}- {number}{node.get('role')}"
    if label:
        head += f' "{label}"'
    start = at
    while True:
        start = text.find(head, start)
        if start < 0:
            return None
        end = start + len(head)
        whole = text[end : end + 1] in ("", "\n", " ")
        if (start == 0 or text[start - 1] == "\n") and whole:
            break
        start = end
    value = node.get("value")
    if value is not None:
        printed = f' [value="{value!s}"'.replace("\r\n", "\n")
        if text.startswith(printed, end):
            end += len(printed)  # whatever the field holds is text, never a line of the tree
    stop = text.find("\n", end)
    stop = len(text) if stop < 0 else stop
    found = _IDENT.search(text[end:stop])
    return start, stop, found[1] if found else ""


def numbered(nodes: Iterable[Row]) -> dict[int, Row]:
    return {n.index: n for n in nodes if n.index >= 0}


def plain_texts(nodes: Iterable[Row]) -> tuple[str, ...]:
    """Plain text without a number (a status line often says what an action did)."""
    return tuple(f"{n.role} {quote(n.name)}" for n in nodes if n.index < 0 and n.role in PLAIN)


def parents(nodes: list[Row]) -> list[int | None]:
    """For each node, the position of what holds it: the nearest one before it that is less
    deep."""
    out: list[int | None] = []
    stack: list[int] = []
    for i, n in enumerate(nodes):
        while stack and nodes[stack[-1]].depth >= n.depth:
            stack.pop()
        out.append(stack[-1] if stack else None)
        stack.append(i)
    return out


def owner(nodes: list[Row], row: Row) -> str:
    """Nearest named container for a control, without copying a field value."""
    index = next((i for i, node in enumerate(nodes) if node is row), None)
    if index is None:
        return ""
    up = parents(nodes)
    while (index := up[index]) is not None:
        parent = nodes[index]
        if parent.name and not parent.password and not parent.field:
            return f"{parent.role} {quote(parent.name, 48)}"
    return ""


def inside(nodes: list[Row], box: int) -> list[Row]:
    """Everything in the container at position ``box``."""
    out = []
    for n in nodes[box + 1 :]:
        if n.depth <= nodes[box].depth:
            break
        out.append(n)
    return out


# ---- numbers that stay with their control --------------------------------------------------------


def carry_refs(old: list[Row], new: list[Row], next_ref: int) -> tuple[list[Row], int]:
    """The new read's controls with the numbers the model already knows. A control keeps its
    number only when it is certainly the same one: the only one with that role, name, id and
    containers before and after, or the same set of twins in the same places. Any other control
    gets a number never used before, so an old number can never press something else."""
    if not old and not next_ref:
        return [replace(n, ref=n.index) for n in new], max((n.index for n in new), default=-1) + 1
    was, now = _by_key(old), _by_key(new)
    kept: dict[int, int] = {}
    for key, mine in now.items():
        before = was.get(key) or []
        if len(before) != len(mine):
            continue
        if len(mine) == 1 or all(
            a.frame is not None and a.frame == b.frame for a, b in zip(before, mine, strict=True)
        ):
            kept |= {b.index: a.ref for a, b in zip(before, mine, strict=True)}
    # A control whose name is its content (a display, a counter) keeps its id, not its name.
    used = set(kept.values())
    ids_before = _unique_ids(n for n in old if n.ref not in used)
    ids_now = _unique_ids(n for n in new if n.index not in kept)
    kept |= {ids_now[k].index: ids_before[k].ref for k in ids_now.keys() & ids_before.keys()}
    kept |= _same_alone(old, new, kept)
    out = []
    for n in new:
        if n.index < 0:
            out.append(replace(n, ref=n.index))
        elif n.index in kept:
            out.append(replace(n, ref=kept[n.index]))
        else:
            out.append(replace(n, ref=next_ref))
            next_ref += 1
    return out, next_ref


def _same_alone(old: list[Row], new: list[Row], kept: dict[int, int]) -> dict[int, int]:
    """Controls still unmatched that are the only one with their role, name and id before and
    after, in an overlapping place. The boxes around a control can change name while it stays:
    a web mail window is named after the subject typed into it, and every field in it got a
    new number, so a check of the field the model had just filled found nothing (2026-12-14)."""
    used = set(kept.values())
    was = Counter((n.role, n.name, n.ident) for n in old if n.index >= 0)
    now = Counter((n.role, n.name, n.ident) for n in new if n.index >= 0)
    before = {(n.role, n.name, n.ident): n for n in old if n.index >= 0 and n.ref not in used}
    out = {}
    for n in new:
        key = (n.role, n.name, n.ident)
        if n.index < 0 or n.index in kept or not n.name or was[key] != 1 or now[key] != 1:
            continue
        a = before.get(key)
        if a is not None and _overlap(a.frame, n.frame):
            out[n.index] = a.ref
    return out


def _overlap(a: tuple[int, int, int, int] | None, b: tuple[int, int, int, int] | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _by_key(nodes: list[Row]) -> dict[tuple[Any, ...], list[Row]]:
    out: dict[tuple[Any, ...], list[Row]] = {}
    up = parents(nodes)
    for i, n in enumerate(nodes):
        if n.index < 0:
            continue
        names, at = [], up[i]
        while at is not None:
            if nodes[at].index < 0 and nodes[at].role != END:
                names.append((nodes[at].role, nodes[at].name))
            at = up[at]
        out.setdefault((n.role, n.name, n.ident, tuple(names)), []).append(n)
    return out


def _unique_ids(nodes: Iterable[Row]) -> dict[tuple[str, str], Row]:
    mine = [n for n in nodes if n.index >= 0 and n.ident]
    count = Counter((n.role, n.ident) for n in mine)
    return {(n.role, n.ident): n for n in mine if count[(n.role, n.ident)] == 1}


# ---- what changed --------------------------------------------------------------------------------


def changes(old: list[Row], new: list[Row]) -> list[str]:
    """What is different, most telling first: what fields hold, what can be pressed now, then
    plain text, what is new and what is gone."""
    before = {n.ref: n for n in old if n.index >= 0}
    after = {n.ref: n for n in new if n.index >= 0}
    held, states, names = [], [], []
    for ref, n in after.items():
        was = before.get(ref)
        if was is None:
            continue
        if n.value != was.value and n.ident != WEB_ROOT and n.value is not None:
            held.append(f"~ {n.describe()} now holds {quote(n.value, MAX_VALUE)}")
        if n.enabled != was.enabled:
            states.append(f"~ {n.describe()} {'can be used now' if n.enabled else 'is disabled'}")
        if n.role in TICKED and n.selected != was.selected:
            states.append(f"~ {n.describe()} is {'ticked' if n.selected else 'not ticked'} now")
        elif n.selected and not was.selected:
            states.append(f"~ {n.describe()} is selected")
        if n.name != was.name:
            names.append(f"~ {n.describe()}")
    old_text = set(plain_texts(old))
    said = [f"~ {t}" for t in plain_texts(new) if t not in old_text]
    missing = set(before) - set(after)
    left = _left_in_lists(old, new, missing) if missing else []
    # A form opening or disappearing matters more than unrelated list and toolbar churn.
    new_fields = [n for n in fields(after) if n.ref not in before]
    lost_fields = [n for n in fields(before) if n.ref not in after]
    form = [f"+ {describe(n)}" for n in new_fields[:6]]
    form += [f"- {n.describe()} left the window" for n in lost_fields[:4]]
    added = _alike([n for r, n in after.items() if r not in before and n not in new_fields], "+")
    gone = _alike([n for r, n in before.items() if r in missing and n not in lost_fields], "-")
    return held + form + states + said + left + names + added + gone


def moved(old: list[Row], new: list[Row]) -> bool:
    """Whether a control is in another place than before: the window scrolled or was laid out
    again, so a point of an earlier screenshot is not where it was."""
    was = {n.ref: n.frame for n in old if n.index >= 0}
    return any(n.ref in was and n.frame != was[n.ref] for n in new if n.index >= 0)


def _left_in_lists(old: list[Row], new: list[Row], gone: set[int]) -> list[str]:
    """What a list still holds after it got shorter: after a search that is the answer, and
    listing only what went hid it (2026-12-12)."""
    up, shorter = parents(old), set()
    for i, n in enumerate(old):
        holder = up[i]
        if n.ref in gone and holder is not None:
            shorter.add((old[holder].ref, n.role))
    out = []
    for i, box in enumerate(new):
        for role in {r for ref, r in shorter if ref == box.ref and r not in PLAIN}:
            kept = [n for n in inside(new, i) if n.role == role]
            if len(kept) <= 8 and box.role in (*LISTS, "Group") and box.name:
                named = ", ".join(n.describe() for n in kept)
                what = f"now has only: {named}" if kept else f"is empty now: no {role} in it"
                out.append(f"~ {box.role} {quote(box.name, 48)} {what}")
    return out


def _alike(rows: list[Row], mark: str) -> list[str]:
    out = []
    for role in dict.fromkeys(r.role for r in rows):
        mine = [r for r in rows if r.role == role]
        out += [f"{mark} {r.describe()}" for r in mine[:SHOWN_ALIKE]]
        if len(mine) > SHOWN_ALIKE:
            out.append(f"{mark} {len(mine) - SHOWN_ALIKE} more {role}")
    return out


def blank(nodes: list[Row]) -> bool:
    """Whether a read shows nothing of what the window holds, only the frame around it."""
    up = parents(nodes)
    # Windows names the bar it puts around a Store app only by its id.
    bars = {i for i, n in enumerate(nodes) if n.ident == "TitleBar"}
    return not any(
        n.role not in ("Window", *FRAME)
        and (n.index >= 0 or (n.name and n.role in PLAIN))
        and up[i] not in bars
        and not _in_frame(nodes, up, i)
        for i, n in enumerate(nodes)
    )


def box_candidate(n: Row) -> bool:
    """A text container may have a driver number even when it has no set_value action."""
    return (
        n.role in BOXES
        and bool(n.name)
        and n.enabled
        and not n.password
        and (n.index < 0 or "text" in n.actions)
    )


def empty_boxes(nodes: list[Row]) -> list[Row]:
    """Named groups that hold nothing: in many web-based apps that is what an empty field for
    people or tags looks like."""
    up = set(parents(nodes))
    return [n for i, n in enumerate(nodes) if box_candidate(n) and n.role != "Pane" and i not in up]


def disabled_buttons(nodes: list[Row]) -> list[Row]:
    """Buttons of the window's content that wait for something; not those of a scroll bar."""
    up = parents(nodes)
    return [
        n
        for i, n in enumerate(nodes)
        if n.role == "Button" and not n.enabled and n.name and not _in_frame(nodes, up, i)
    ]


def dialog_at(nodes: list[Row]) -> int | None:
    """The position of a dialog open over a page. Windows lists it inside the page, so a model
    kept looking for the controls behind it (2026-12-12)."""
    up, found = parents(nodes), None
    for i, n in enumerate(nodes):
        if n.role not in DIALOGS or n.modal is False:
            continue
        if (
            n.role == "Window"
            and n.modal is None
            and not any(child.index >= 0 or box_candidate(child) for child in inside(nodes, i))
        ):
            # Embedded panes can be empty Window nodes. Their role alone doesn't
            # establish that the rest of the form is blocked.
            continue
        at = up[i]
        while at is not None:
            if nodes[at].role == "Document":
                found = i
                break
            at = up[at]
    return found


def _dialogs(nodes: list[Row]) -> list[int]:
    """Web dialogs that may cover a page, in the window's order."""
    up, out = parents(nodes), []
    for i, n in enumerate(nodes):
        if n.role not in DIALOGS or n.modal is False or not n.web or not n.name:
            continue
        at = up[i]
        while at is not None and nodes[at].role != "Document":
            at = up[at]
        if at is not None:
            out.append(i)
    return out


Contents = Callable[[str, str], list[list[tuple[str, str]]] | None]


def close_dialogs(nodes: list[Row], contents: Contents) -> list[Row]:
    """Mark where each web dialog really ends. The window read leaves out boxes without a
    name, so what follows a dialog looked as if it were in it: the page's own buttons were
    listed as the dialog's and its Send button was left out, and a model pressed the page's
    button that opens a second form instead (2026-12-14). ``contents`` gives, for a role and
    name, the (role, name) of everything really inside each such container, from Windows; with
    no answer the read stays as it was."""
    found = _dialogs(nodes)
    if not found:
        return nodes
    out, asked = list(nodes), {}
    for i in reversed(found):
        box = out[i]
        if (box.role, box.name) not in asked:
            asked[box.role, box.name] = contents(box.role, box.name)
        real = asked[box.role, box.name]
        twins = [j for j in found if (nodes[j].role, nodes[j].name) == (box.role, box.name)]
        if not real or len(real) != len(twins):
            continue  # Windows does not say which is which
        mine = inside(out, i)
        kept = _matched(mine, real[twins.index(i)])
        if kept < len(mine):
            mark = Row(index=-(1_000_000 + i), role=END, depth=box.depth, web=True)
            out.insert(i + 1 + kept, mark)
    return out


def _matched(rows: list[Row], real: list[tuple[str, str]]) -> int:
    """How many of ``rows``, from the first, are among ``real`` in the same order; the read
    leaves some of ``real`` out, never adds to it."""
    j = 0
    for count, row in enumerate(rows):
        if row.role == END:
            return count
        while j < len(real) and not _same_control(row, real[j]):
            j += 1
        if j == len(real):
            return count
        j += 1
    return len(rows)


def _same_control(row: Row, real: tuple[str, str]) -> bool:
    role, name = real
    return row.role == role and (not row.name or not name or row.name == redact_text(name))


def active(nodes: list[Row]) -> list[Row]:
    at = dialog_at(nodes)
    return nodes if at is None else inside(nodes, at)


def form_summary(nodes: list[Row]) -> str:
    """Put actionable fields before a long tree. Never include field values here."""
    scope = active(nodes)
    typed = fields(numbered(scope))
    paired = {n.name for n in scope if n.role == "Button"}
    boxes = [n for n in empty_boxes(scope) if n.index >= 0 or n.name in paired]
    if not typed and not boxes:
        return ""
    shown = [n.describe() + (" (has text)" if n.value else "") for n in typed[:8]]
    for box in boxes[:4]:
        target = box.describe() if box.index >= 0 else quote(box.name, 80)
        shown.append(target + " (fill by name, skip same-name button)")
    return "Form targets for fill, by name or number: " + "; ".join(shown)[:620]


def dialog_note(nodes: list[Row]) -> str:
    """A line about the open dialog ("" for none)."""
    at = dialog_at(nodes)
    if at is None:
        return ""
    name, mine = nodes[at].name, numbered(inside(nodes, at))
    said = f"A dialog is open in this window{f': {quote(name, 80)}' if name else ''}. "
    said += "Finish or close it before using anything behind it."
    if typed := fields(mine):
        said += f" Its fields: {listed(typed)}."
    if buttons := [r for r in mine.values() if r.role == "Button" and r.enabled and r.name]:
        # What finishes the dialog first: a mail form has a row of formatting buttons, and its
        # Send button fell past the list's end (2026-12-14).
        buttons.sort(key=lambda r: not (page_signals.sends(r.name) or page_signals.kind(r.name)))
        said += f" Its buttons: {listed(buttons)}."
    return said


# ---- what the model reads ------------------------------------------------------------------------


def describe(n: Row) -> str:
    """One control on one line, with what it holds and whether it can be used."""
    head = f"[{n.ref}] {n.role}" if n.index >= 0 else n.role
    if n.name:
        head += f" {quote(n.name)}"
    elif n.ident and n.index >= 0:
        head += f" (id {n.ident[:40]})"
    if n.password:
        head += " (password, for the user)"
    elif n.field and n.value is not None:
        head += f" = {quote(n.value, MAX_VALUE)}" if n.value else " = (empty)"
    if not n.enabled:
        head += " (disabled)"
    if n.role in TICKED:
        head += " (ticked)" if n.selected else " (not ticked)"
    elif n.selected:
        head += " (selected)"
    return head


def render(nodes: list[Row], only: set[int] | None = None, tabs: bool = True) -> str:
    """The window for the model: what is in the open dialog, else what is in the page, then the
    frame. Long runs of the same kind are one line with a count; a field, a disabled button or
    plain text is never folded away. ``only``: positions to print, for a search. ``tabs``: whether
    to name a browser's open tabs."""
    up = parents(nodes)
    hidden = {i for i, n in enumerate(nodes) if _in_frame(nodes, up, i)}
    top = dialog_at(nodes)
    first = set() if top is None else set(range(top, top + 1 + len(inside(nodes, top))))
    page = [i for i in range(len(nodes)) if i not in hidden and i not in first]
    if only is not None:
        return "\n".join(_lines(nodes, up, sorted(only), fold=False))
    parts = []
    if first:
        parts.append("\n".join(_lines(nodes, up, sorted(first))))
        parts.append("Behind the dialog (unavailable until it closes):")
    # Before the page: a long page is cut, and what comes after it is lost.
    if tabs:
        parts.append(open_tabs([nodes[i] for i in sorted(hidden)]))
    parts.append("\n".join(_lines(nodes, up, page)))
    frame = [nodes[i] for i in sorted(hidden) if nodes[i].name and nodes[i].role == "Button"]
    if frame and any(n.enabled for n in frame):
        named = ", ".join(f"[{n.ref}] {quote(n.name, 40)}" for n in frame if n.enabled)
        parts.append(f"Window frame: {named}")
    return "\n".join(p for p in parts if p)


def open_tabs(frame: list[Row]) -> str:
    """The tabs around a page, on one line. A window's title names only the tab that shows,
    so a page the user already had open was not found and opened again (2026-12-25)."""
    tabs = [n for n in frame if n.role == "TabItem" and n.name and n.index >= 0]
    if len(tabs) < 2:
        return ""
    # The one that shows always gets a place.
    tabs.sort(key=lambda n: not n.selected)
    shown = tabs[:MAX_TABS]
    named = ", ".join(
        f"[{n.ref}] {quote(tab_name(n.name), MAX_TAB_NAME)}"
        + (" (showing now)" if n.selected else "")
        for n in shown
    )
    left = len(tabs) - len(shown)
    more = f", and {left} more (all work by name; a query finds one)" if left else ""
    return f"Open tabs, click one to show it: {named}{more}"


def _in_frame(nodes: list[Row], up: list[int | None], i: int) -> bool:
    """Part of the window's own frame: its title bar, scroll bars, and, around a web page, the
    buttons that are not in the page."""
    page = any(n.web for n in nodes)
    if page and not nodes[i].web and nodes[i].role != "Document":
        return True
    at: int | None = i
    while at is not None:
        if nodes[at].role in FRAME:
            return True
        at = up[at]
    return False


def _lines(nodes: list[Row], up: list[int | None], keep: list[int], fold: bool = True) -> list[str]:
    boxes, holders = {id(n) for n in empty_boxes(nodes)}, set(up)
    empty = {i for i in keep if id(nodes[i]) in boxes}
    out: list[str] = []
    headed: int | None = None
    i = 0
    while i < len(keep):
        at = keep[i]
        n = nodes[at]
        if n.index < 0 and n.role not in PLAIN:
            # A container prints when it holds something directly, or is empty but named: an
            # empty named box is often the field itself.
            if at in empty:
                out.append(f"{describe(n)} = (empty box; fill checks focus before typing)")
            i += 1
            continue
        box = up[at]
        if box != headed and box is not None and nodes[box].index < 0 and nodes[box].name:
            out.append(f"{describe(nodes[box])}:")
        headed = box
        run = [at]
        while i + len(run) < len(keep):
            k = keep[i + len(run)]
            same = nodes[k].role == n.role and up[k] == box and nodes[k].index >= 0
            if not same or n.field or n.role in PLAIN or not nodes[k].enabled:
                break
            run.append(k)
        if fold and len(run) > MAX_ALIKE and n.index >= 0 and n.enabled:
            named = ", ".join(
                f"[{nodes[k].ref}] {quote(nodes[k].name, 48)}" for k in run[:SHOWN_ALIKE]
            )
            where = quote(nodes[box].name, 48) if box is not None and nodes[box].name else n.role
            out.append(
                f"{len(run)} {n.role} controls: {named}, … (all work by name; "
                f"query {where} lists them)"
            )
            i += len(run)
            continue
        bare = n.role in LISTS and at not in holders
        out.append(f"{describe(n)} (nothing in it)" if bare else describe(n))
        i += 1
    return out


def find(nodes: list[Row], query: str) -> tuple[set[int], int]:
    """Positions of what mentions ``query`` (``a|b`` for either), with what holds each, and how
    many matched. Whole words first: "To" is not "Toolbar". A container's name means what is in
    it."""
    wanted = [q.strip().casefold() for q in query.split("|") if q.strip()]

    def texts(n: Row) -> str:
        return f"{n.role} {n.name} {n.value or ''}".casefold()

    hits = (
        [
            i
            for i, n in enumerate(nodes)
            if any(re.search(rf"(?<!\w){re.escape(q)}(?!\w)", texts(n)) for q in wanted)
        ]
        or [i for i, n in enumerate(nodes) if any(q in texts(n) for q in wanted)]
        or [
            i
            for i, n in enumerate(nodes)
            if n.name and any(fuzzy_score(q, n.name) >= 0.78 for q in wanted)
        ]
    )
    keep, up = set(hits), parents(nodes)
    for i in hits:
        if nodes[i].name.casefold() in wanted and nodes[i].role not in DIALOGS:
            keep |= set(range(i + 1, i + 1 + len(inside(nodes, i))))
        at = up[i]
        while at is not None:
            if nodes[at].index < 0:
                keep.add(at)
                break
            at = up[at]
    return keep, len(hits)
