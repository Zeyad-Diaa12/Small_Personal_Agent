"""``browser_fill``: several fields of a page in one step, each one checked (ADR-0069).

Filling a form one field per step costs a model step for each. The rules are those of computer
use's ``fill``: a field is the one with the name or number the model gave; a list of suggestions
is answered only with the exact match; Enter is never pressed, and the button that finishes the
form stays a call of its own; it stops at the first field it cannot confirm."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from playwright.sync_api import Error, Locator, Page

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.shared.text import shield
from spa_core.shared.urls import host_of
from spa_core.tools.base import NeedsUser, ToolFailed
from spa_core.tools.builtin.browser.runner import BrowserRunner

FIELDS = ("textbox", "searchbox", "combobox", "spinbutton", "checkbox", "radio", "switch")
TICKED = ("checkbox", "radio", "switch")
YES = ("yes", "true", "on", "checked", "ticked")
NO = ("no", "false", "off", "not checked", "unchecked", "not ticked")
TIMEOUT_MS = 5_000
OFFERS_MS = 600  # how long suggestions may take to show
HELD = "e => e.value ?? e.innerText ?? ''"
IS_SELECT = "e => e.tagName === 'SELECT'"
# Keep evidence local to this widget. An unrelated form finishing a background
# check can enable buttons at the same time as a rejected choice.
_DISABLED_ACTIONS = """input => {
    const scope = input.closest('form,dialog,[role=form],[role=dialog],fieldset,section')
        || input.closest('label')?.parentElement || input.parentElement;
    if (!scope) return [];
    const owned = '[role=form],form,dialog,[role=dialog],fieldset,section';
    return Array.from(scope.querySelectorAll('button:disabled,input[type=submit]:disabled,' +
        '[role=button][aria-disabled=true]'))
        .filter(button => button.closest(owned) === input.closest(owned) &&
            button.form === input.form && button.getClientRects().length)
        .map(button => button.getAttribute('data-spa-n')).filter(Boolean);
}"""


class Stop(Exception):
    """This field could not be filled; the message says why."""


def wanted(a: dict[str, Any]) -> dict[str, str]:
    """The fields and texts of a call, in order."""
    given = a.get("fields")
    if not isinstance(given, dict) or not given:
        raise ToolFailed('browser_fill needs fields, e.g. {"fields": {"City": "Oslo"}}.')
    if any(not str(k).strip() or not isinstance(v, str | int | float) for k, v in given.items()):
        raise ToolFailed("Each field needs its name or number and the text to put in it.")
    return {str(k).strip(): str(v) for k, v in given.items()}


def typed(a: dict[str, Any]) -> str:
    """Text a ``browser_fill`` call would type, for the policy; empty on unusable input."""
    try:
        items = wanted(a)
    except ToolFailed:
        return ""
    return "\n".join(f"{k}: {v}" for k, v in items.items())


def resolve(b: BrowserRunner, label: str) -> Element:
    """The one field a name or a number means, or ToolFailed with the fields there are."""
    if b.current is None:
        raise ToolFailed("Error: read the page first (browser_read).")
    fields = [e for e in b.current.elements if e.role in FIELDS or e.kind]
    clean = label.strip("[]\"' ").casefold()
    named = [e for e in fields if e.name.strip().casefold() == clean]
    if not named and clean.isdecimal():
        named = [e for e in fields if e.n == int(clean)]
    if len(named) == 1:
        if host_of(named[0].frame_url or b.current.url) != host_of(b.current.url):
            raise ToolFailed(f"'{label}' is in a frame of another site: use browser_type for it.")
        return named[0]
    listed = "\n".join(reader.line(e) for e in (named or fields)[:30]) or "(no fields)"
    why = "several fields have this name; use its number" if named else "no field has this name"
    raise ToolFailed(f"Error: '{label}': {why}. Nothing was typed. Fields:\n{shield(listed)}")


def fill(b: BrowserRunner, page: Page, texts: dict[str, str]) -> str:
    before = b.current
    done: list[str] = []
    left = list(texts)
    for label, text in texts.items():
        try:
            el = resolve(b, label)
            target = b.locate_target(page, {"n": el.n})
            kind = str(target.evaluate(reader.FIELD_KIND) or "")
            if kind in ("password", "card", "signin"):
                raise b.left_to_user(el.n, kind)
            if target.is_disabled():
                raise Stop("it is disabled; the page wants something else first.")
            said = _one(b, page, el, target, text)
        except NeedsUser:
            raise
        except (Stop, ToolFailed, Error) as exc:
            said = str(exc).strip().splitlines()[0] if isinstance(exc, Error) else str(exc)
            out = f"Stopped at '{label}': {said}"
            if done:
                out += "\nAlready filled in and checked, do not repeat these:\n" + "\n".join(done)
            if left[1:]:
                out += "\nNot tried yet: " + ", ".join(f"'{n}'" for n in left[1:]) + "."
            raise ToolFailed(out) from exc
        done.append(f"- {label}: {said}")
        left.pop(0)
    if before is not None and b.current is not None:
        # What changed is told against the page before the first field; numbers stay used up.
        b.views[id(page)] = replace(before, next_n=b.current.next_n)
    return f"Filled in and checked {len(done)} of {len(texts)} fields:\n" + "\n".join(done)


def _one(b: BrowserRunner, page: Page, el: Element, target: Locator, text: str) -> str:
    if el.role in TICKED:
        answer = text.strip().casefold()
        if answer not in YES + NO:
            raise Stop('it takes "yes" or "no".')
        target.set_checked(answer in YES, timeout=TIMEOUT_MS)
        return "is checked" if answer in YES else "is not checked"
    if target.evaluate(IS_SELECT):
        return _select(target, text)
    target.fill(text, timeout=TIMEOUT_MS)
    if el.role == "combobox" and text.strip():
        picked = _offered(b, page, target, text)
        if picked:
            return picked
    held = str(target.evaluate(HELD) or "")
    if _flat(held) != _flat(text):
        raise Stop(f"it shows {held[:120]!r} instead of the text.")
    return f"now holds {held[:120]!r}"


def _select(target: Locator, text: str) -> str:
    offered = [str(t).strip() for t in target.locator("option").all_inner_texts()]
    same = [t for t in offered if _flat(t) == _flat(text)]
    if len(same) != 1:
        raise Stop(f"it does not offer {text!r}. It offers: {', '.join(offered[:20])}")
    target.select_option(label=same[0], timeout=TIMEOUT_MS)
    if target.evaluate("e => e.selectedOptions[0]?.label") != same[0]:
        raise Stop("the selected option did not stick. Check the field before continuing.")
    return f"now holds {same[0]!r}"


def _offered(b: BrowserRunner, page: Page, target: Locator, text: str) -> str:
    """Choose only an exact option belonging to this field, then check commitment."""
    old = {e.n for e in b.current.elements} if b.current else set()
    owner = target.get_attribute("aria-controls") or target.get_attribute("aria-owns")
    for delay in (OFFERS_MS, OFFERS_MS):
        page.wait_for_timeout(delay)
        view = _read(b, page)
        offers = []
        for el in view.elements:
            if el.role != "option" or not el.name or el.off:
                continue
            if owner:
                if not reader.locate(page, view, el.n).evaluate(
                    "(e, ids) => ids.some(id => e.ownerDocument.getElementById(id)?.contains(e))",
                    owner.split(),
                ):
                    continue
            elif el.n in old:
                continue
            offers.append(el)
        if offers:
            break
    exact = [e for e in offers if _flat(e.name) == _flat(text)]
    if len(exact) == 1:
        option = reader.locate(page, view, exact[0].n)
        # Without ARIA ownership require an adjacent list, not another widget's result.
        if not owner and not option.evaluate(
            """(e, input) => {
                const list = e.closest('[role=listbox]');
                return !!list && (input.nextElementSibling === list ||
                    (input.parentElement?.tagName === 'LABEL' &&
                     input.parentElement.nextElementSibling === list));
            }""",
            target.element_handle(timeout=TIMEOUT_MS),
        ):
            raise Stop("cannot tell which field owns this option. Check the choices.")
        before = str(target.evaluate(HELD) or "")
        disabled = set(target.evaluate(_DISABLED_ACTIONS))
        option.click(timeout=TIMEOUT_MS)
        for delay in (100, 250, 500):
            page.wait_for_timeout(delay)
            held = str(target.evaluate(HELD) or "")
            if _flat(held) == _flat(text) and target.get_attribute("aria-invalid") != "true":
                selected = option.count() == 1 and option.get_attribute("aria-selected") == "true"
                closed = not option.is_visible() and target.get_attribute("aria-expanded") != "true"
                # Dismissing the popup can leave exactly the same uncommitted
                # query behind. Require another visible signal in that case.
                enabled = False
                if closed and disabled:
                    current = _read(b, page)
                    enabled = any(
                        e.token in disabled and e.role == "button" and not e.off
                        for e in current.elements
                    )
                if selected or (closed and (held != before or enabled)):
                    return f"chose {exact[0].name!r}"
        raise Stop("choice not confirmed. Check this field before proceeding. Do not submit.")
    if offers:
        listed = "\n".join(reader.line(e) for e in offers[:8])
        raise Stop(f"typed, but not chosen. Click the right one of:\n{shield(listed)}")
    if owner or target.get_attribute("aria-expanded") == "true":
        raise Stop(
            "text entered, but no matching choice appeared. Check the list before proceeding."
        )
    return ""


def _read(b: BrowserRunner, page: Page) -> PageView:
    b.current = b.views[id(page)] = reader.read(page, since=b.current)
    return b.current


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()
