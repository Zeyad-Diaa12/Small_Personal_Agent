"""``fill``: put text into the fields of a window by name, and check each one (ADR-0069).

Filling a form used to take the model one step to find each field, one to focus it, one to type
and one to look, and nothing said whether the app had taken the text. Here the model says what
should be where, and code does the rest. The rules:

- A field is the one with the name the model gave. Nothing is typed anywhere else, also when the
  window has only one field.
- A web-based app gets real keys or nothing. Setting a value there can show the text in the window
  while the app itself never hears of it, and Windows cannot tell such a field from any other.
- A box that is only a group (names, tags) must hold the cursor, as Windows reports it, before a
  key is sent. A name typed there counts only once the app made it an entry of its own.
- A tick box takes yes or no, and counts once the window shows it that way.
- Enter and Tab are never pressed: either can send, save or move on. Pressing the button that
  finishes the form stays a separate call with its own approval.
- It stops at the first field it cannot confirm, and says what is done and what is not.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations import win32_ui, win32_uia
from spa_core.integrations.cua import predicates, scene
from spa_core.integrations.cua.constants import WEB_HOSTS
from spa_core.integrations.cua.schema import as_int
from spa_core.integrations.cua_grounding import Row, quote
from spa_core.tools.base import ErrorKind, ToolFailed

if TYPE_CHECKING:
    from spa_core.integrations.cua.driver import CuaDriver

CHECKS = (0.25, 0.4, 0.7, 1.0)  # waits before each look at whether the app took the text
TALL = 60  # a field this high takes several lines
MAX_LEFT = 4  # more lists than this are a page of its own, not a slip
MODES = ("replace", "add")
YES = ("yes", "true", "on", "ticked", "checked", "selected")
NO = ("no", "false", "off", "not ticked", "unticked", "unchecked")
Call = Callable[[dict[str, Any]], str]


class Stop(Exception):
    """This field could not be filled; the message says why and what to do."""

    def __init__(self, message: str, *, kind: ErrorKind) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


def unavailable(_: dict[str, Any]) -> str:
    raise Stop("computer use cannot type real keys right now", kind="ENVIRONMENT_MISSING")


@dataclass(frozen=True)
class Target:
    """Where a text goes: a field the driver can address, or a named box it cannot."""

    row: Row
    group: bool = False  # ``row`` is a named box without a number, not a field


@dataclass(frozen=True)
class PendingEntry:
    text: str
    # A re-render can give unrelated controls fresh numbers. Keep only candidate identities.
    baseline: frozenset[tuple[str, str]]


@dataclass
class Form:
    """The driver calls one ``fill`` uses, and the window it works in."""

    driver: CuaDriver
    args: dict[str, Any]
    set_value: Call
    type_text: Call
    press: Call
    fronted: bool = False
    done: list[str] = field(default_factory=list)

    @property
    def window(self) -> int:
        return as_int(self.args.get("window_id")) or 0

    @property
    def where(self) -> dict[str, Any]:
        return {"pid": self.args.get("pid"), "window_id": self.args.get("window_id")}

    def view(self) -> grounding.View:
        view = self.driver._view(self.args)
        if view is None:
            raise ToolFailed(
                "SPA could not read this window, so it filled nothing in.", kind="STALE_STATE"
            )
        return view

    def look(self, wait: float) -> grounding.View:
        """The window as it is now."""
        if self.driver.settle:
            time.sleep(wait)
        raw = json.loads((self.driver._read or self.set_value)(self.driver._reading(self.args)))
        view = self.driver._keep(self.args, raw.get("structured") or {}, str(raw.get("text") or ""))
        if view is None or not view.rows:
            raise Stop(
                "SPA could not read the window after typing; read it to check",
                kind="VERIFICATION_FAILED",
            )
        if view.frame_only:
            raise Stop(
                "the page is no longer visible. Check the result before typing again",
                kind="VERIFICATION_FAILED",
            )
        return view

    def token(self, row: Row) -> dict[str, Any]:
        now = self.view().numbered(row.ref) if row.ref >= 0 else row
        if now is None:
            raise Stop(
                "that field is not in the window any more; read the window again",
                kind="STALE_STATE",
            )
        return {"element_token": f"{self.view().snapshot}:{now.index}"}


COPIED = re.compile(r"\[(\d+)\]\s+(.+)", re.DOTALL)


def wanted(args: dict[str, Any]) -> dict[str, str]:
    """The fields and texts of a call, in order."""
    given = args.get("fields")
    if not isinstance(given, dict) or not given:
        raise ToolFailed(
            'fill needs fields, e.g. {"fields": {"Title": "Team lunch"}}.', kind="INVALID_ARGS"
        )
    if len(given) > 1 and given.get("existing") in MODES:
        raise ToolFailed(
            'Nothing typed. Put existing outside fields, e.g. {"fields":{"Details":"text"},'
            '"existing":"add"}. Keep existing content unless the user asked to replace it. '
            'For a field literally named "existing", use its number.',
            kind="INVALID_ARGS",
        )
    out = {}
    for label, text in given.items():
        if isinstance(text, list):
            text = "; ".join(str(t) for t in text)
        if not str(label).strip() or not isinstance(text, str | int | float):
            raise ToolFailed(
                "Each field needs its name and the text to put in it.", kind="INVALID_ARGS"
            )
        out[str(label).strip()] = str(text)
    return out


def shown(args: dict[str, Any]) -> str | None:
    """What a call would put where, for the approval card."""
    try:
        return "\n".join(f"{label}: {text}" for label, text in wanted(args).items())
    except ToolFailed:
        return None


def resolve(view: grounding.View, label: str) -> Target:
    """The one place a label means. With a dialog open, only what is in the dialog."""
    nodes = view.nodes
    scope = scene.active(nodes)
    if copied := COPIED.fullmatch(label.strip()):
        # A whole row copied from the window, as in '[12] Edit "Subject"': its number counts
        # when its words are that control's (2026-12-14).
        mine = [r for r in scene.numbered(scope).values() if r.ref == int(copied[1])]
        row = mine[0] if mine else None
        if row is not None and row.name and row.name.casefold() in copied[2].casefold():
            label = copied[1]
    clean = label.strip().strip("\"'").casefold()
    rows = scene.numbered(scope)
    if any(r.password and r.name.casefold() == clean for r in rows.values()):
        raise Stop("it is a password field, which the user fills in", kind="PERMISSION_OR_LOCKED")
    typed = {r.index: r for r in grounding.fields(rows)}
    exact = [r for r in typed.values() if r.name.casefold() == clean]
    number = label.strip().strip("[]")
    if number.isdecimal() and not exact:
        usable = [
            r
            for r in rows.values()
            if r.index in typed or r.role in scene.TICKED or scene.box_candidate(r)
        ]
        numbered = next((r for r in usable if r.ref == int(number)), None)
        if numbered is not None:
            if scene.box_candidate(numbered):
                clean = numbered.name.casefold()
            else:
                return Target(numbered)
    if len(exact) == 1:
        return Target(exact[0])
    if len(exact) > 1:
        named = "; ".join(r.describe() for r in exact[:6])
        raise Stop(
            f"several fields have this name: {named}. Use the number instead of the name",
            kind="INVALID_ARGS",
        )
    ticks = [r for r in rows.values() if r.role in scene.TICKED and r.name.casefold() == clean]
    if len(ticks) == 1 and not number.isdecimal():
        return Target(ticks[0])
    named_boxes = [
        (i, n) for i, n in enumerate(scope) if scene.box_candidate(n) and n.name.casefold() == clean
    ]
    if len(named_boxes) > 1:
        raise Stop(
            "several boxes have this name. Read the window and choose a unique field",
            kind="INVALID_ARGS",
        )
    for i, box in named_boxes:
        mine = grounding.fields(scene.numbered(scene.inside(scope, i)))
        if len(mine) == 1:
            return Target(mine[0])
        if not mine:
            return Target(box, group=True)
    # A label printed just before a field without a name of its own.
    for i, n in enumerate(scope[:-1]):
        after = scope[i + 1]
        if n.name.casefold() == clean and after.index in typed and not after.name:
            return Target(after)
    try:
        return Target(grounding.resolve_label(typed, label, whole_words=True)[0])
    except ToolFailed as exc:
        here = grounding.listed(list(typed.values()))
        boxes = ", ".join(
            f"'{n.name}'"
            for i, n in enumerate(scope)
            if scene.box_candidate(n)
            and n.role == "Group"
            and n.name
            and not any(m.index < 0 or m.field for m in scene.inside(scope, i))
        )
        said = f"no field has this name. The fields here: {here or 'none'}"
        if boxes and len(boxes) < 400:
            said += f"; boxes: {boxes}"
        if scope is not nodes:
            said += ". " + scene.dialog_note(nodes)
        raise Stop(said, kind="FORM_SCOPE") from exc


def unsure(view: grounding.View, window: int, label: str) -> bool:
    """Whether typing at ``label`` would send keys to a box that does not say it holds text: they
    could be shortcuts there, so the user is asked first."""
    try:
        target = resolve(view, label)
    except Stop:
        return False  # nothing will be typed
    if not target.group:
        return False
    found = win32_uia.boxes(window, target.row.name)
    return len(found) != 1 or not found[0].text


def run(form: Form) -> str:
    """Fill every field in turn; raises with what was done when one cannot be confirmed."""
    texts = wanted(form.args)
    mode = str(form.args.get("existing") or "")
    before, behind = form.view().nodes, form.view().behind
    left = list(texts)
    for label, text in texts.items():
        try:
            said = _fill_one(form, label, text, mode)
        except Stop as stop:
            said = _stopped(form, label, str(stop), left[1:])
            raise ToolFailed(said, kind=stop.kind, target=label) from stop
        form.done.append(f"- {label}: {said}")
        left.pop(0)
    view = form.view()
    out = f"Filled in and checked {len(form.done)} of {len(texts)} fields:\n" + "\n".join(form.done)
    states = [c for c in scene.changes(before, view.nodes) if c.endswith(("now", "is disabled"))]
    if states:
        out += "\n" + "\n".join(states[:6])
    empty = still_empty(view)
    if empty and len(empty) <= 8:
        out += f"\nStill empty: {', '.join(empty)}."
        stuck = [n.describe() for n in scene.disabled_buttons(view.nodes)]
        if stuck and len(stuck) <= 3:
            out += f" Still disabled: {', '.join(stuck)}."
    if alone := lists_left(before, view.nodes, texts):
        out += f"\nNot changed: {', '.join(alone)}."
    if behind is None and (note := scene.dialog_note(view.nodes)):
        out += f"\n{note}"
    return out


def lists_left(before: list[Row], now: list[Row], texts: Iterable[str]) -> list[str]:
    """The drop-downs of the form this call did not name, with what they still show. One without
    a choice is not empty to SPA: it shows words like "none chosen", in any language."""
    named = {t.strip("[]\"' ").casefold() for t in texts}
    was = {(n.role, n.name, n.value) for n in before}
    left = [
        f"'{n.name}' still shows {quote(n.value)}"
        for n in scene.active(now)
        if n.role == "ComboBox"
        and n.enabled
        and n.name
        and n.value
        and (n.role, n.name, n.value) in was
        and not named & {n.name.casefold(), str(n.ref)}
        and not predicates.is_lookup(n.name)
    ]
    return left if len(left) <= MAX_LEFT else []


def still_empty(view: grounding.View) -> list[str]:
    """What a person would still see empty: fields, and boxes that hold nothing."""
    nodes = scene.active(view.nodes)
    out = [
        f"'{name}'"
        for name, value in grounding.filled_in(scene.numbered(nodes))
        if not value.strip() and name and not predicates.is_lookup(name)
    ]
    paired = {n.name for n in nodes if n.role == "Button"}
    return out + [
        f"the box '{n.name}'"
        for n in scene.empty_boxes(nodes)
        if n.name in paired or "text" in n.actions
    ]


def _stopped(form: Form, label: str, why: str, left: list[str]) -> str:
    out = f"Stopped at '{label}': {why.rstrip('.')}."
    if form.done:
        out += "\nAlready filled in and checked, do not repeat these:\n" + "\n".join(form.done)
    if left:
        out += "\nNot tried yet: " + ", ".join(f"'{n}'" for n in left) + "."
    return out


def _fill_one(form: Form, label: str, text: str, mode: str) -> str:
    target = resolve(form.view(), label)
    aimed = form.driver._show_pointer("set_value", form.args, target.row)
    try:
        out = _fill_target(form, label, text, mode, target)
    except BaseException:
        if aimed:
            form.driver._pointer_done(form.args, False)
        raise
    if aimed:
        form.driver._pointer_done(form.args, True)
    return out


def _fill_target(form: Form, label: str, text: str, mode: str, target: Target) -> str:
    if target.group:
        return _fill_box(form, target.row, text)
    row = target.row
    if row.role in scene.TICKED:
        return _tick(form, row, text)
    if not text.strip() and not row.value:
        return "is empty already"
    if row.value is not None and _same(row.value, text):
        return "already holds this"
    if row.role == "ComboBox" and "text" not in row.actions and (row.web or _web_window(form)):
        return _choose_in_menu(form, row, text)
    many = (
        "\n" in (row.value or "")
        or row.role == "Document"
        or bool(row.frame and row.frame[3] >= TALL)
    )
    adding = False
    if row.value and many:
        if mode != "replace" and text.strip() and row.value.strip().startswith(text.strip() + "\n"):
            return "already starts with this text, kept the rest"
        # A blank first line leaves space for the new content. Never infer replacement.
        if not mode and row.value.startswith("\n") and text.strip():
            mode = "add"
        if mode not in MODES or (mode == "add" and not text.strip()):
            raise Stop(
                f"it already holds {quote(row.value, 80)}. To preserve it call fill with "
                f'{{"fields":{{{json.dumps(label)}:"your text"}},"existing":"add"}}. '
                'Use "replace" only if the user asked to discard it',
                kind="VERIFICATION_FAILED",
            )
        adding = mode == "add"
        if adding:
            # The model may give the entire desired field, including its existing footer.
            # Type only new lines and preserve the original formatting.
            suffix = row.value.strip()
            if suffix and text.rstrip().endswith("\n" + suffix):
                text = text.rstrip().removesuffix(suffix).rstrip()
                if not text:
                    return "already holds this"
    if "\n" in text and not many:
        raise Stop("it takes one line, and the text has several", kind="INVALID_ARGS")
    web = row.web or _web_window(form)
    if web:
        _type_web(form, row, text, adding)
    else:
        value = text + _suffix(row.value) if adding else text
        form.set_value(form.where | form.token(row) | {"value": value.replace("\n", "\r\n")})
    held = _confirm(form, row, text, adding)
    if held is None and not web and not row.value and _may_type(form):
        # Some native fields ignore a value that is set; they were empty, so nothing doubles.
        _type_web(form, row, text, adding)
        held = _confirm(form, row, text, adding)
    if held is None:
        actual = form.view().numbered(row.ref)
        if actual and not actual.password and actual.value and actual.value != row.value:
            raise Stop(
                f"the field now holds {quote(actual.value, 160)}, different from the request. "
                "Inspect the difference before continuing. Do not append the text again",
                kind="VERIFICATION_FAILED",
            )
        raise Stop(
            "the window does not show the text, so it most likely did not go in",
            kind="VERIFICATION_FAILED",
        )
    was = f" (it held {quote(row.value, 60)})" if row.value and not adding else ""
    kept = " (existing text preserved)" if adding else ""
    return f"now holds {quote(held, 160)}{was}{kept}"


def _suffix(value: str | None) -> str:
    old = value or ""
    return old if old.startswith("\n") else "\n" + old


def _tick(form: Form, row: Row, text: str) -> str:
    """A tick box or a choice button, pressed only when it is not already as asked."""
    answer = _flat(text).casefold()
    if answer not in YES + NO or (row.role == "RadioButton" and answer in NO):
        raise Stop(
            'it takes "yes" or "no"' if row.role == "CheckBox" else 'it only takes "yes"',
            kind="INVALID_ARGS",
        )
    on = answer in YES
    said = "ticked" if on else "not ticked"
    if row.selected == on:
        return f"is {said} already"
    if form.driver._click is None or not row.enabled or predicates.finishes(row.name):
        raise Stop(
            f"fill cannot change it. Click {row.describe()} yourself", kind="PERMISSION_OR_LOCKED"
        )
    form.driver._into_view(form.args, row)
    form.driver._click(form.where | form.token(row))
    for wait in CHECKS:
        now = form.look(wait).numbered(row.ref)
        if now is not None and now.selected == on:
            return f"is {said} now"
    raise Stop(
        f"the window does not show it as {said}; click it, then check", kind="VERIFICATION_FAILED"
    )


def _choose_in_menu(form: Form, menu: Row, choice: str) -> str:
    """A page's drop-down takes its choice from the keyboard: typing a name selects it."""
    _need_front(form)
    opened = [n.name for n in form.view().nodes if n.role == "ListItem" and n.web and n.name]
    form.type_text(form.where | FRONT | form.token(menu) | {"text": choice})
    held = _confirm(form, menu, choice, False, any_case=True)
    if opened:
        form.press(form.where | FRONT | {"key": "escape"})  # closes the open list, keeps the choice
        held = _confirm(form, menu, choice, False, any_case=True)
    if held is None:
        raise Stop(
            f"it does not offer {quote(choice)} by that exact name. Click it to see its choices",
            kind="NEEDS_SELECTION",
        )
    return f"now holds {quote(held)}"


def _confirm(
    form: Form, row: Row, text: str, adding: bool, *, any_case: bool = False
) -> str | None:
    """What the field holds once it is what was asked for; None when it never is."""
    for wait in CHECKS:
        now = form.look(wait).numbered(row.ref)
        if now is None or now.value is None:
            continue
        held = _flat(now.value)
        asked = _flat(text + _suffix(row.value) if adding else text)
        if any_case:
            held, asked = held.casefold(), asked.casefold()
        if held == asked:
            return now.value
    return None


def _flat(text: str) -> str:
    return " ".join(text.split())


def _same(held: str, text: str) -> bool:
    return bool(text.strip()) and _flat(held) == _flat(text)


def _web_window(form: Form) -> bool:
    web = any(n.web for n in form.view().nodes)
    return web or win32_ui.has_class(form.window, *WEB_HOSTS)


def _may_type(form: Form) -> bool:
    return form.driver._may_front()


def _need_front(form: Form) -> None:
    """The window in front once for the whole form, so it does not flicker for every field."""
    if not _may_type(form):
        raise Stop(
            "this app takes text only with its window in front for a moment, and that is off in "
            "Settings > Computer use. Tell the user",
            kind="PERMISSION_OR_LOCKED",
        )
    if not form.fronted and form.driver._front is not None:
        form.driver._front(form.where)
        form.fronted = True


FRONT = {"delivery_mode": "foreground"}


def _type_web(form: Form, row: Row, text: str, adding: bool) -> None:
    """Real keys into a numbered field. Focusing puts the cursor at its start; what is there is
    selected first when the text replaces it."""
    _need_front(form)
    # A web renderer may consume the first key sequence just to transfer focus.
    # Focus the exact named field first when Windows can identify it uniquely.
    # Never retry typing after uncertain delivery.
    target = form.token(row)
    if row.name and row.web and row.role in ("Edit", "Document"):
        matches = win32_uia.boxes(form.window, row.name)
        if len(matches) == 1 and matches[0].role == row.role and matches[0].text:
            box = matches[0]
            if box.password or not box.enabled or not win32_uia.focus(form.window, box):
                raise Stop(
                    "the field could not be focused safely, so nothing was typed",
                    kind="VERIFICATION_FAILED",
                )
            target = {}
    if row.value and not adding:
        form.press(form.where | target | FRONT | {"key": "a", "modifiers": ["ctrl"]})
        _keys(form, text, {})
        if not text:
            form.press(form.where | FRONT | {"key": "delete"})  # only what is selected
    else:
        if adding:
            form.press(form.where | target | FRONT | {"key": "home", "modifiers": ["ctrl"]})
        _keys(form, text, target if not adding else {})
        if adding and not (row.value or "").startswith("\n"):
            _new_line(form)


def _keys(form: Form, text: str, first: dict[str, Any]) -> None:
    """The text as keys, lines joined with Shift+Enter: Enter alone sends in many apps."""
    for i, line in enumerate(text.split("\n")):
        if i:
            _new_line(form)
        if line:
            form.type_text(form.where | FRONT | {"text": line} | (first if i == 0 else {}))


def _new_line(form: Form) -> None:
    form.press(form.where | FRONT | {"key": "return", "modifiers": ["shift"]})


def _fill_box(form: Form, box: Row, text: str) -> str:
    """A box that is only a group: each entry is typed and then chosen from what the app offers."""
    _need_front(form)
    entries = [t.strip() for t in text.replace("\n", ";").split(";") if t.strip()]
    if not entries:
        raise Stop("there is nothing to type", kind="INVALID_ARGS")
    added = []
    for entry in entries:
        if _entry(form.view().nodes, box, entry):
            added.append(f"{quote(entry)} was there already")
            continue
        key = (as_int(form.args.get("pid")) or 0, form.window)
        previous = form.driver.unsettled.get(key, {}).get(box.name)
        if previous and pending(form.view(), box.name, previous.text):
            # A cached snapshot may predate the popup closing or the user clearing the box.
            again = form.look(CHECKS[0])
            if _empty(again, box, previous):
                again = form.look(CHECKS[1])
            if _entry(again.nodes, box, entry):
                added.append(f"{quote(entry)} was there already")
                continue
            if not _empty(again, box, previous):
                raise Stop(pending_hint(again, box.name, previous), kind="NEEDS_SELECTION")
        _cursor_in(form, box)
        previous = PendingEntry(
            entry,
            frozenset(
                (n.role, n.name) for n in form.view().nodes if n.role in OPTION_ROLES and n.name
            ),
        )
        form.driver.unsettled.setdefault(key, {})[box.name] = previous
        try:
            form.type_text(form.where | FRONT | {"text": entry})
        except ToolFailed as exc:
            if predicates.focus_denied(str(exc)):
                form.driver.unsettled[key].pop(box.name, None)
            raise
        added.append(_choose(form, box, previous))
        form.driver.unsettled[key].pop(box.name, None)
    return "; ".join(added)


def _cursor_in(form: Form, box: Row) -> None:
    """Put the cursor in the box and have Windows confirm it, or type nothing."""
    found = win32_uia.boxes(form.window, box.name)
    if len(found) != 1:
        many = "more than one box has" if found else "no box that takes the cursor has"
        raise Stop(
            f"{many} this name, so nothing was typed. Click it first, then use type_text",
            kind="INVALID_ARGS" if found else "NOT_FOUND",
        )
    if found[0].password:
        raise Stop("it is a password field, which the user fills in", kind="PERMISSION_OR_LOCKED")
    if not found[0].enabled:
        raise Stop("this field is disabled", kind="STALE_STATE")
    if not win32_uia.focus(form.window, found[0]):
        raise Stop(
            "SPA could not put the cursor in it, so nothing was typed", kind="VERIFICATION_FAILED"
        )


OPTION_ROLES = {"Button", "MenuItem", "ListItem", "DataItem"}


def options(view: grounding.View, name: str, item: PendingEntry) -> list[Row]:
    """Only new choices inside this field or an open suggestion list, never navigation."""
    nodes = scene.active(view.nodes)
    up = scene.parents(nodes)
    found = []
    for i, n in enumerate(nodes):
        if (
            n.role not in OPTION_ROLES
            or not n.enabled
            or n.ref < 0
            or not n.name
            or (n.role, n.name) in item.baseline
        ):
            continue
        exact = matches_entry(n.name, item.text)
        if not exact and (
            "@" in item.text or not _flat(n.name).casefold().startswith(_flat(item.text).casefold())
        ):
            continue
        parent = up[i]
        while parent is not None:
            group = nodes[parent]
            if group.role in ("List", "ListBox", "Menu", "DataGrid") or (
                group.name == name and scene.box_candidate(group)
            ):
                found.append(n)
                break
            if group.role in ("Tree", "TreeItem", "ToolBar", "MenuBar"):
                break
            parent = up[parent]
    return found


def _empty(view: grounding.View, box: Row, item: PendingEntry) -> bool:
    if (
        view.partial
        or view.frame_only
        or view.needs_read
        or scene.dialog_at(view.nodes) is not None
    ):
        return False
    boxes = [
        i
        for i, n in enumerate(view.nodes)
        if n.role == box.role and n.name == box.name and scene.box_candidate(n)
    ]
    if len(boxes) != 1 or scene.inside(view.nodes, boxes[0]) or options(view, box.name, item):
        return False
    return not any(
        (n.role in scene.PLAIN or n.field) and matches_entry(n.value or n.name, item.text)
        for n in view.nodes
    )


def pending_hint(view: grounding.View, name: str, item: PendingEntry) -> str:
    choices = options(view, name, item)
    head = f"Entry in {quote(name)} is still unconfirmed. "
    if choices:
        return (
            head
            + "Click the matching choice by element_index: "
            + "; ".join(n.describe() for n in choices[:5])
            + ". Do not retype or submit."
        )
    if any(n.name == name and scene.box_candidate(n) and _empty(view, n, item) for n in view.nodes):
        return head + "The box is empty. Retry fill by field name, not the adjacent button."
    return head + "No verified choice yet. Do not click navigation, retype or submit."


def _choose(form: Form, box: Row, item: PendingEntry) -> str:
    """After typing one entry: pick the only exact match the app offers, then make sure the app
    made an entry of it."""
    entry = item.text
    offers: list[Row] = []
    shown = False
    for wait in CHECKS:
        view = form.look(wait)
        if _entry(view.nodes, box, entry):
            return f"added {quote(entry)}"
        shown = shown or any(
            n.role in scene.PLAIN and matches_entry(n.name, entry) for n in view.nodes
        )
        offers = options(view, box.name, item)
        if any(matches_entry(n.name, entry) for n in offers):
            break
    exact = [n for n in offers if matches_entry(n.name, entry)]
    if any(n.role == "Button" for n in exact):
        raise Stop(
            "text is pending, not selected. Check and click the matching choice: "
            + "; ".join(n.describe() for n in exact[:4])
            + ". Then resume fill. Do not retype or press Enter",
            kind="NEEDS_SELECTION",
        )
    if len(exact) != 1:
        if offers:
            listed = "; ".join(n.describe() for n in offers[:5])
            raise Stop(
                f"typed {quote(entry)}, not confirmed as chosen. Click the right one of: {listed}",
                kind="NEEDS_SELECTION",
            )
        if not shown:
            raise Stop(
                "the window does not show the text, so it most likely did not go in",
                kind="VERIFICATION_FAILED",
            )
        raise Stop(
            f"typed {quote(entry)}, but the app offered nothing to choose and has not taken it "
            "as an entry yet. Inspect choices with get_window_state. Do not retype or press Enter",
            kind="NEEDS_SELECTION",
        )
    if predicates.finishes(exact[0].name):
        raise Stop(
            f"typed {quote(entry)}. Click {exact[0].describe()} yourself to choose it",
            kind="NEEDS_SELECTION",
        )
    click = form.driver._click
    if click is None:
        raise Stop(
            f"typed {quote(entry)}. Click {exact[0].describe()} to choose it",
            kind="NEEDS_SELECTION",
        )
    form.driver._into_view(form.args, exact[0])
    click(form.where | form.token(exact[0]))
    for wait in CHECKS:
        nodes = form.look(wait).nodes
        if _entry(nodes, box, exact[0].name) or _entry(nodes, box, entry):
            return f"added {quote(exact[0].name)}"
    raise Stop(
        f"chose {exact[0].describe()}, but the box does not show it as an entry; read the window",
        kind="VERIFICATION_FAILED",
    )


def pending(view: grounding.View, name: str, entry: str) -> bool:
    """Whether what was typed into the box ``name`` is still not an entry of it."""
    return not any(
        _entry(view.nodes, n, entry)
        for n in view.nodes
        if scene.box_candidate(n) and n.name == name
    )


def matches_entry(offered: str, entry: str) -> bool:
    """Whether an offered choice is the one that was typed: the same name, or the same address
    beside a name."""
    a, b = _flat(offered).casefold(), _flat(entry).casefold()
    return a == b or (
        "@" in b and a.count("@") == 1 and b in a.replace("<", " ").replace(">", " ").split()
    )


def _entry(nodes: list[Row], box: Row, text: str) -> bool:
    """Whether the box holds ``text`` as an entry of its own: a control, not loose text."""
    for i, n in enumerate(nodes):
        if n.role == box.role and n.name == box.name:
            near = scene.inside(nodes, i)
            # A neighboring button may still be a suggestion. Only a selected
            # sibling is evidence of a committed entry outside the box.
            if not near:
                for sibling in nodes[i + 1 : i + 6]:
                    if sibling.depth < n.depth or sibling.field or scene.box_candidate(sibling):
                        break
                    if (
                        sibling.depth == n.depth
                        and sibling.selected
                        and sibling.role in ("Button", "ListItem")
                    ):
                        near.append(sibling)
            up = scene.parents(near)
            for j, m in enumerate(near):
                if m.role in (*scene.PLAIN, "Edit", "MenuItem", "DataItem", "TreeItem"):
                    continue
                if not matches_entry(m.name, text) or (m.role == "ListItem" and not m.selected):
                    continue
                # A button nested in the box's popup is an offer, not a committed token.
                parent = up[j]
                while parent is not None and near[parent].role not in (
                    "List",
                    "ListBox",
                    "Menu",
                    "Tree",
                    "DataGrid",
                ):
                    parent = up[parent]
                if parent is None:
                    return True
            return False
    return False
