"""``browser_fill``: several fields of a page in one step, each one checked (ADR-0069, ADR-0076).

Every field is answered in order: ``filled``, ``already right`` (nothing typed, no input event),
``refused`` (with the page's own reason or why SPA cannot fill it), or ``not found`` (with up to
five closest field names). Enter is never pressed, and the button that finishes the form stays a
call of its own."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, replace
from typing import Any

from playwright.sync_api import Error, JSHandle, Locator, Page
from playwright.sync_api import TimeoutError as PageTimeout

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView, StaleRead
from spa_core.shared import page_signals as danger
from spa_core.shared.text import shield
from spa_core.shared.urls import host_of, redact
from spa_core.tools.base import ErrorKind, NeedsUser, ToolFailed
from spa_core.tools.builtin.browser import form_lists, form_values
from spa_core.tools.builtin.browser.runner import NOT_INSTRUCTIONS, BrowserRunner

FIELDS = ("textbox", "searchbox", "combobox", "spinbutton", "checkbox", "radio", "switch")
TICKED = ("checkbox", "radio", "switch")
YES = ("yes", "true", "on", "checked", "ticked")
NO = ("no", "false", "off", "not checked", "unchecked", "not ticked")
TIMEOUT_MS = 5_000
CHECK_MS = 2_000
BLUR_WAIT_MS = 150
HELD = "e => e.value ?? e.innerText ?? ''"
IS_SELECT = "e => e.tagName === 'SELECT'"
MAX_OFFERED = 20  # options of a list named in one message
IS_CHECKED = "e => e.tagName === 'INPUT' ? !!e.checked : e.getAttribute('aria-checked') === 'true'"
VALIDATION_STATE = """e => {
    const text = n => (n.textContent || '').replace(/\\s+/g, ' ').trim();
    const fromIds = attr => {
        const raw = e.getAttribute(attr);
        if (!raw) return '';
        const root = e.getRootNode();
        return raw.split(/\\s+/).map(id => root.getElementById && root.getElementById(id))
            .filter(Boolean).map(text).filter(Boolean).join(' ');
    };
    const ariaInvalid = e.getAttribute('aria-invalid') === 'true';
    const vMsg = e.validationMessage
        ? String(e.validationMessage).replace(/\\s+/g, ' ').trim()
        : '';
    const errMsg = fromIds('aria-errormessage');
    const desc = (ariaInvalid || vMsg) ? fromIds('aria-describedby') : '';
    let siblingErr = '';
    if ((ariaInvalid || vMsg) && e.parentElement) {
        const sel = '[role="alert"], .error, .field-error, .invalid-feedback';
        const box = e.parentElement.querySelector(sel);
        if (box) siblingErr = text(box);
    }
    const invalid = ariaInvalid || !!(e.validity && e.validity.customError) ||
        !!(e.validity && !e.validity.valid);
    const reason = (errMsg || vMsg || desc || siblingErr || '').slice(0, 160);
    return { invalid, reason };
}"""
# Buttons that wait for this choice. None while another field is still open: they may wait for that.
_DISABLED_ACTIONS = """input => {
    const scope = input.closest('form,dialog,[role=form],[role=dialog],fieldset,section')
        || input.closest('label')?.parentElement || input.parentElement;
    if (!scope) return [];
    const owned = '[role=form],form,dialog,[role=dialog],fieldset,section';
    const fields = Array.from(scope.querySelectorAll(
        'input:not([type=hidden],[type=submit],[type=button],[type=reset],[type=image]),select,textarea'))
        .filter(f => f !== input && f.closest(owned) === input.closest(owned) &&
            f.form === input.form && f.getClientRects().length);
    const open = f => f.disabled || f.readOnly ? false : f.type === 'checkbox' ? !f.checked :
        f.type !== 'radio' ? !f.value :
        !fields.some(o => o.type === 'radio' && o.name === f.name && o.checked);
    if (fields.some(open)) return [];
    return Array.from(scope.querySelectorAll('button:disabled,input[type=submit]:disabled,' +
        '[role=button][aria-disabled=true]'))
        .filter(button => button.closest(owned) === input.closest(owned) &&
            button.form === input.form && button.getClientRects().length)
        .map(button => button.getAttribute('data-spa-n')).filter(Boolean);
}"""
# Only used as a before/after equality boolean inside the browser; never logged or returned.
_HIDDEN_VALUES = """input => {
    const scope = input.closest('form,dialog,[role=form],[role=dialog],fieldset,section')
        || input.closest('label')?.parentElement || input.parentElement;
    if (!scope) return [];
    const owned = '[role=form],form,dialog,[role=dialog],fieldset,section';
    return Array.from(scope.querySelectorAll('input[type=hidden]'))
        .filter(h => h.closest(owned) === input.closest(owned) && h.form === input.form)
        .map(h => h.value);
}"""


class Stop(Exception):
    """This field could not be filled; the message says why."""

    def __init__(self, reason: str, *, kind: ErrorKind = "VERIFICATION_FAILED") -> None:
        super().__init__(reason)
        self.kind: ErrorKind = kind


@dataclass
class FieldResult:
    label: str
    status: str  # "filled" | "already right" | "refused" | "not found"
    detail: str
    kind: ErrorKind | None = None

    def line(self) -> str:
        return f"- {self.label}: {self.status} ({self.detail})"


@dataclass
class CheckRecord:
    index: int
    label: str
    by_number: bool
    el: Element
    expected: str
    input_type: str
    is_phone: bool
    kind: str  # "text" | "ticked" | "select" | "choice"
    want_checked: bool = False


def wanted(a: dict[str, Any]) -> dict[str, str]:
    """The fields and texts of a call, in order."""
    given = a.get("fields")
    if not isinstance(given, dict) or not given:
        raise ToolFailed(
            'browser_fill needs fields, e.g. {"fields": {"City": "Oslo"}}.',
            kind="INVALID_ARGS",
        )
    if any(not str(k).strip() or not isinstance(v, str | int | float) for k, v in given.items()):
        raise ToolFailed(
            "Each field needs its name or number and the text to put in it.",
            kind="INVALID_ARGS",
        )
    return {str(k).strip(): str(v) for k, v in given.items()}


def typed(a: dict[str, Any]) -> str:
    """Text a ``browser_fill`` call would type, for the policy; empty on unusable input."""
    try:
        items = wanted(a)
    except ToolFailed:
        return ""
    return "\n".join(f"{k}: {v}" for k, v in items.items())


def _fillable(view: PageView) -> list[Element]:
    return [e for e in (view.all_elements or view.elements) if e.role in FIELDS or e.kind]


def matching_fields(view: PageView, label: str) -> list[Element]:
    """All fillable fields matching ``label`` by name (or number if no name matches)."""
    fields = _fillable(view)
    clean = label.strip("[]\"' ").casefold()
    named = [e for e in fields if e.name.strip().casefold() == clean]
    if not named and clean.isdecimal():
        named = [e for e in fields if e.n == int(clean)]
    return named


def choice_kind(view: PageView | None, texts: dict[str, str]) -> str | None:
    """Whether an option this call would choose in a list pays or deletes: a list may act as soon
    as something is chosen, so it counts like pressing a button of that name."""
    if view is None:
        return None
    kinds = {
        danger.kind(text)
        for label, text in texts.items()
        if any(el.is_list for el in matching_fields(view, label))
    }
    return "payment" if "payment" in kinds else "delete" if "delete" in kinds else None


def _is_by_number(view: PageView, label: str) -> bool:
    clean = label.strip("[]\"' ").casefold()
    if not clean.isdecimal():
        return False
    fields = _fillable(view)
    return not any(e.name.strip().casefold() == clean for e in fields)


def _closest(fields: list[Element], label: str, limit: int = 5) -> list[str]:
    """Up to ``limit`` closest field names for a label that did not match."""
    names: list[str] = []
    seen: set[str] = set()
    for e in fields:
        name = e.name.strip()
        if not name:
            continue
        low = name.casefold()
        if low not in seen:
            seen.add(low)
            names.append(name)
    if not names:
        return []
    q = label.strip("[]\"' ").casefold()
    if q.isdecimal():
        return [f"[{e.n}] {e.name}" for e in fields[:limit] if e.name.strip()]
    by_low = {n.casefold(): n for n in names}
    out: list[str] = []
    for key in difflib.get_close_matches(q, list(by_low), n=limit, cutoff=0.35):
        out.append(by_low[key])
    words = [w for w in q.split() if len(w) > 1]
    if words and len(out) < limit:
        for n in names:
            low = n.casefold()
            if n not in out and any(w in low for w in words):
                out.append(n)
                if len(out) >= limit:
                    break
    return out[:limit]


def lookup(view: PageView, label: str) -> tuple[Element | None, str, ErrorKind, list[str]]:
    """Find one field in ``view.all_elements`` or return ``(None, reason, kind, closest)``."""
    fields = _fillable(view)
    named = matching_fields(view, label)
    if len(named) == 1:
        el = named[0]
        if host_of(el.frame_url or view.url) != host_of(view.url):
            return None, "in a frame of another site; use browser_type for it", "FORM_SCOPE", []
        return el, "", "UNKNOWN", []
    if len(named) > 1:
        hints = [f"[{e.n}] {e.name}" for e in named[:5]]
        return (
            None,
            f"several fields have this name; use its number ({', '.join(hints)})",
            "NEEDS_SELECTION",
            hints,
        )
    closest = _closest(fields, label)
    if closest:
        listed = ", ".join(repr(c) for c in closest)
        return None, f"closest: {listed}", "NOT_FOUND", closest
    return None, "no fields on the page", "NOT_FOUND", []


def resolve(b: BrowserRunner, label: str) -> Element:
    """The one field a name or a number means in ``all_elements``, or ToolFailed."""
    if b.current is None:
        raise ToolFailed("Error: read the page first (browser_read).", kind="STALE_STATE")
    el, reason, kind, _ = lookup(b.current, label)
    if el is not None:
        return el
    if kind == "FORM_SCOPE":
        raise ToolFailed(f"'{label}' is {reason}.", kind="FORM_SCOPE", target=label)
    if kind == "NEEDS_SELECTION":
        raise ToolFailed(f"Error: '{label}': {reason}.", kind="NEEDS_SELECTION", target=label)
    raise ToolFailed(
        f"Error: '{label}': no field has this name ({reason}).",
        kind="NOT_FOUND",
        target=label,
    )


def _human_error(exc: Error) -> str:
    """Turn a Playwright error into a plain short message without internal selector details."""
    low = str(exc).casefold()
    if "cannot type text into input[type=number]" in low or "malformed value" in low:
        return "not a valid value for this field."
    if "clicking the checkbox did not change its state" in low:
        return "the toggle did not keep the new state."
    if "not an <input>" in low or "does not have a role allowing" in low:
        return "this element does not take typed text."
    if "disabled" in low:
        return "it is disabled; the page wants something else first."
    if "execution context was destroyed" in low or "navigation" in low:
        return "a new page loaded."
    if "timeout" in low or "intercepts pointer events" in low:
        return "something on the page covers it or it did not respond in time."
    return "the page did not accept this value."


def _validation(target: Locator) -> tuple[bool, str]:
    try:
        raw = target.evaluate(VALIDATION_STATE, timeout=CHECK_MS)
    except Error:
        return False, ""
    if not isinstance(raw, dict):
        return False, ""
    return bool(raw.get("invalid")), str(raw.get("reason") or "").strip()


def page_epoch(page: Page) -> str:
    try:
        return str(page.evaluate("() => window.__spaEpoch || ''") or "")
    except Error:
        return ""


def _summary_kind(
    results: list[FieldResult], stopped_by_change: bool, *, dialog_failed: bool = False
) -> ErrorKind:
    if dialog_failed:
        return "VERIFICATION_FAILED"
    if stopped_by_change:
        return "STALE_STATE"
    failed = [r for r in results if r.status in ("refused", "not found")]
    kinds = {r.kind for r in failed if r.kind is not None}
    if "NEEDS_SELECTION" in kinds:
        return "NEEDS_SELECTION"
    if "COVERED" in kinds:
        return "COVERED"
    if failed and all(r.status == "not found" for r in failed):
        return "NOT_FOUND"
    if "VERIFICATION_FAILED" in kinds:
        return "VERIFICATION_FAILED"
    if "INVALID_ARGS" in kinds:
        return "INVALID_ARGS"
    if "FORM_SCOPE" in kinds:
        return "FORM_SCOPE"
    if "STALE_STATE" in kinds:
        return "STALE_STATE"
    return "UNKNOWN"


def _fail_summary(
    results: list[FieldResult],
    not_tried: list[str],
    *,
    page_url: str,
    stopped_by_change: bool,
    reason: str = "",
    dialog_notes: list[str] | None = None,
) -> ToolFailed:
    done = [r for r in results if r.status in ("filled", "already right")]
    failed = [r for r in results if r.status in ("refused", "not found")]
    dialog_failed = bool(dialog_notes)
    if dialog_failed:
        head = "Stopped after the page opened a dialog."
    elif stopped_by_change and reason:
        head = f"Stopped after changing the page ({reason})."
    else:
        head = f"Filled {len(done)} of {len(results) + len(not_tried)} fields."
    page_body = [r.line() for r in results]
    if dialog_notes:
        page_body.extend(dialog_notes)
    parts = [
        head,
        f'<web_page url="{redact(page_url)}">',
        NOT_INSTRUCTIONS,
        shield("\n".join(page_body)),
        "</web_page>",
    ]
    if done:
        parts.append(
            "Already filled in and checked, do not repeat these:\n"
            + "\n".join(f"- {r.label}" for r in done)
        )
    if not_tried:
        parts.append("Not tried yet: " + ", ".join(f"'{shield(n)}'" for n in not_tried) + ".")
    target = failed[0].label if failed else (not_tried[0] if not_tried else "")
    return ToolFailed(
        "\n".join(parts),
        kind=_summary_kind(results, stopped_by_change, dialog_failed=dialog_failed),
        target=target,
    )


def _told(b: BrowserRunner, el: Element, detail: str, plain: str) -> str:
    """What to say about a field: never what it holds, or held, when SPA filled in one of the
    user's details there (ADR-0077)."""
    return plain if b.veil.holds(el.token) else detail


def _new_page_result(
    b: BrowserRunner,
    results: list[FieldResult],
    total: int,
    *,
    checked: bool = True,
) -> str:
    b.unconfirmed_fields.clear()
    verb = "Filled in and checked" if checked else "Filled in"
    return f"{verb} {len(results)} of {total} fields (a new page loaded):\n" + "\n".join(
        r.line() for r in results
    )


def leave_and_recheck(
    b: BrowserRunner,
    page: Page,
    results: list[FieldResult],
    records: list[CheckRecord],
    start_epoch: str,
    notes_start: int,
) -> tuple[bool, list[str]]:
    """Leave the last field like a person and re-check filled/already-right fields after blur."""
    if page_epoch(page) != start_epoch:
        return True, []
    if len(b.notes) > notes_start:
        return False, list(b.notes[notes_start:])
    if not records:
        return False, []
    try:
        page.evaluate(
            "() => { const a = document.activeElement; "
            "if (a && a !== document.body && a.blur) a.blur(); }"
        )
        page.wait_for_timeout(BLUR_WAIT_MS)
    except Error:
        pass
    if page_epoch(page) != start_epoch:
        return True, []
    if len(b.notes) > notes_start:
        return False, list(b.notes[notes_start:])
    fresh_view: PageView | None = None
    for rec in records:
        target: Locator | None = None
        rebound = False
        try:
            target = b.locate_target(page, {"n": rec.el.n})
        except StaleRead:
            rebound = True
            if not rec.by_number:
                if fresh_view is None:
                    fresh_view = form_lists.read_view(b, page)
                cand, _, _, _ = lookup(fresh_view, rec.label)
                if cand is not None and cand.role == rec.el.role:
                    try:
                        target = b.locate_target(page, {"n": cand.n})
                    except (StaleRead, Error):
                        target = None
            if target is None:
                results[rec.index] = FieldResult(
                    rec.label,
                    "refused",
                    "the page cleared or replaced this field after a later one was filled",
                    "VERIFICATION_FAILED",
                )
                continue
        except Error:
            continue
        try:
            invalid, v_reason = _validation(target)
            if rec.kind == "ticked":
                now = bool(target.evaluate(IS_CHECKED, timeout=CHECK_MS))
                ok = now == rec.want_checked and not invalid
                bad_detail = v_reason or "the toggle changed after leaving the field"
            elif rec.kind == "select":
                now_label = str(
                    target.evaluate("e => e.selectedOptions[0]?.label || ''", timeout=CHECK_MS)
                    or ""
                )
                ok = form_values.flat(now_label) == form_values.flat(rec.expected) and not invalid
                bad_detail = v_reason or (
                    "the page cleared or replaced this field after a later one was filled"
                    if rebound
                    else f"after leaving it shows {b.veil.held(now_label, page.url)[:120]!r}"
                )
            else:
                held = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
                matches = form_values.values_match(
                    "" if rec.kind == "choice" else rec.input_type,
                    held,
                    rec.expected,
                    is_phone=rec.is_phone,
                )
                ok = matches and not invalid
                bad_detail = v_reason or (
                    "the page cleared or replaced this field after a later one was filled"
                    if rebound
                    else f"after leaving it shows {b.veil.held(held, page.url)[:120]!r}"
                )
            if not ok:
                results[rec.index] = FieldResult(
                    rec.label,
                    "refused",
                    _told(b, rec.el, bad_detail, "it changed after leaving the field"),
                    "VERIFICATION_FAILED",
                )
        except Error:
            continue
    return False, []


def fill(b: BrowserRunner, page: Page, texts: dict[str, str]) -> str:
    before_view = b.current
    if before_view is None:
        raise ToolFailed("Error: read the page first (browser_read).", kind="STALE_STATE")
    start_epoch = page_epoch(page)
    notes_start = len(b.notes)
    results: list[FieldResult] = []
    records: list[CheckRecord] = []
    keys = list(texts)
    asked = choice_kind(before_view, texts)
    b.last_unconfirmed_list = None

    for idx, label in enumerate(keys):
        text = texts[label]
        active_view = b.current or before_view
        by_number = _is_by_number(before_view, label)
        el, reason, miss_kind, _ = lookup(active_view, label)
        if el is None:
            status = "not found" if miss_kind == "NOT_FOUND" else "refused"
            results.append(FieldResult(label, status, reason, miss_kind))
            continue
        try:
            target = b.locate_target(page, {"n": el.n})
        except StaleRead as exc:
            rebound: Element | None = None
            rebound_target: Locator | None = None
            if not by_number:
                fresh = form_lists.read_view(b, page)
                cand, _, _, _ = lookup(fresh, label)
                if cand is not None and cand.role == el.role:
                    try:
                        rebound_target = b.locate_target(page, {"n": cand.n})
                        rebound = cand
                    except StaleRead:
                        rebound = None
                        rebound_target = None
            if rebound is None or rebound_target is None:
                results.append(
                    FieldResult(label, "refused", "the page replaced this field", "STALE_STATE")
                )
                raise _fail_summary(
                    results,
                    keys[idx + 1 :],
                    page_url=page.url,
                    stopped_by_change=True,
                    reason=exc.why,
                ) from exc
            el = rebound
            target = rebound_target

        try:
            kind = str(target.evaluate(reader.FIELD_KIND, timeout=CHECK_MS) or "")
            if kind in ("password", "card", "signin"):
                raise b.left_to_user(el.n, kind)
            if target.is_disabled():
                results.append(
                    FieldResult(
                        label,
                        "refused",
                        "it is disabled; the page wants something else first",
                        "VERIFICATION_FAILED",
                    )
                )
                continue
            if danger.kind(text) and not asked and target.evaluate(IS_SELECT, timeout=CHECK_MS):
                raise Stop("it became a list; read the page again first.", kind="STALE_STATE")
            b.veil.typed(el.token, text)
            status, detail, rec = fill_one(
                b, page, label, by_number, el, target, text, len(results)
            )
            if status == "already right" and b.veil.holds(el.token):
                status = "filled"  # "already" would say that a guess is right
            results.append(FieldResult(label, status, _told(b, el, detail, "it holds this text")))
            if rec is not None:
                records.append(rec)
        except NeedsUser:
            raise
        except Stop as exc:
            told = _told(b, el, str(exc), "the field did not take this text")
            results.append(FieldResult(label, "refused", told, exc.kind))
        except PageTimeout as exc:
            if page_epoch(page) != start_epoch:
                if idx + 1 == len(keys) and all(
                    r.status in ("filled", "already right") for r in results
                ):
                    results.append(
                        FieldResult(
                            label, "filled", "a new page loaded before this field could be checked"
                        )
                    )
                    return _new_page_result(b, results, len(texts), checked=False)
                raise _fail_summary(
                    results,
                    keys[idx + 1 :],
                    page_url=page.url,
                    stopped_by_change=True,
                    reason="a new page loaded",
                ) from exc
            found = reader.on_top(target, b.current)
            if found:
                first_line = found.splitlines()[0]
                results.append(FieldResult(label, "refused", f"covered: {first_line}", "COVERED"))
            else:
                results.append(
                    FieldResult(label, "refused", "timed out waiting for field", "COVERED")
                )
        except Error as exc:
            msg = str(exc).casefold()
            if (
                page_epoch(page) != start_epoch
                or "execution context was destroyed" in msg
                or "navigation" in msg
            ):
                if idx + 1 < len(keys):
                    raise _fail_summary(
                        results,
                        keys[idx + 1 :],
                        page_url=page.url,
                        stopped_by_change=True,
                        reason="a new page loaded",
                    ) from exc
                if all(r.status in ("filled", "already right") for r in results):
                    results.append(
                        FieldResult(
                            label, "filled", "a new page loaded before this field could be checked"
                        )
                    )
                    return _new_page_result(b, results, len(texts), checked=False)
                break
            results.append(FieldResult(label, "refused", _human_error(exc), "VERIFICATION_FAILED"))

        if page_epoch(page) != start_epoch:
            if idx + 1 < len(keys):
                raise _fail_summary(
                    results,
                    keys[idx + 1 :],
                    page_url=page.url,
                    stopped_by_change=True,
                    reason="a new page loaded",
                )
            if all(r.status in ("filled", "already right") for r in results):
                return _new_page_result(b, results, len(texts), checked=True)
            raise _fail_summary(
                results,
                [],
                page_url=page.url,
                stopped_by_change=True,
                reason="a new page loaded",
            )
        if len(b.notes) > notes_start:
            dialog_notes = list(b.notes[notes_start:])
            raise _fail_summary(
                results,
                keys[idx + 1 :],
                page_url=page.url,
                stopped_by_change=True,
                dialog_notes=dialog_notes,
            )

    new_page, dialog_notes = leave_and_recheck(b, page, results, records, start_epoch, notes_start)
    if dialog_notes:
        raise _fail_summary(
            results,
            [],
            page_url=page.url,
            stopped_by_change=True,
            dialog_notes=dialog_notes,
        )
    if any(r.status in ("refused", "not found") for r in results):
        raise _fail_summary(results, [], page_url=page.url, stopped_by_change=False)

    if new_page:
        return _new_page_result(b, results, len(texts), checked=True)
    if b.current is not None:
        # What changed is told against the page before the first field; numbers stay used up.
        b.views[id(page)] = replace(before_view, next_n=b.current.next_n)
    return f"Filled in and checked {len(results)} of {len(texts)} fields:\n" + "\n".join(
        r.line() for r in results
    )


def fill_one(
    b: BrowserRunner,
    page: Page,
    label: str,
    by_number: bool,
    el: Element,
    target: Locator,
    text: str,
    result_index: int,
) -> tuple[str, str, CheckRecord | None]:
    if el.role in TICKED:
        answer = text.strip().casefold()
        if answer not in YES + NO:
            raise Stop('it takes "yes" or "no".', kind="INVALID_ARGS")
        want = answer in YES
        already = bool(target.evaluate(IS_CHECKED, timeout=CHECK_MS))
        if already == want:
            rec = CheckRecord(
                result_index, label, by_number, el, "", "", False, "ticked", want_checked=want
            )
            return "already right", "is checked" if want else "is not checked", rec
        if el.role == "radio" and not want:
            raise Stop(
                "a radio button cannot be turned off directly; pick another choice in the group.",
                kind="INVALID_ARGS",
            )
        if el.role in TICKED and bool(
            target.evaluate(reader.CAN_CLICK_VIA_LABEL, timeout=CHECK_MS)
        ):
            target.evaluate("e => e.click()", timeout=TIMEOUT_MS)
        else:
            target.set_checked(want, timeout=TIMEOUT_MS)
        now = bool(target.evaluate(IS_CHECKED, timeout=CHECK_MS))
        if now != want:
            raise Stop("the toggle did not keep the new state.", kind="VERIFICATION_FAILED")
        rec = CheckRecord(
            result_index, label, by_number, el, "", "", False, "ticked", want_checked=want
        )
        return "filled", "is checked" if want else "is not checked", rec

    if target.evaluate(IS_SELECT, timeout=CHECK_MS):
        return _select(target, label, by_number, el, text, result_index)

    input_type = el.input_type or str(
        target.evaluate(
            "e => e.tagName === 'INPUT' ? (e.type || '').toLowerCase() : ''", timeout=CHECK_MS
        )
        or ""
    )
    ac = el.autocomplete.casefold()
    is_phone = input_type == "tel" or "tel" in ac.split()
    value, err = form_values.normalize_value(input_type, text, is_phone=is_phone)
    if value is None:
        raise Stop(err, kind="INVALID_ARGS")

    is_search = bool(target.evaluate(form_lists.IS_SEARCH_FIELD, timeout=CHECK_MS))
    is_aria = bool(target.evaluate(form_lists.IS_ARIA_COMBO, timeout=CHECK_MS))
    check_lists = (
        el.role != "spinbutton"
        and input_type not in form_lists.NO_LIST_TYPES
        and target.evaluate("e => e.tagName !== 'TEXTAREA'", timeout=CHECK_MS)
    )
    held_before = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
    expanded_before = target.get_attribute("aria-expanded") == "true"
    unconfirmed = el.token in b.unconfirmed_fields

    if (
        held_before
        and form_values.values_match(input_type, held_before, value, is_phone=is_phone)
        and not expanded_before
        and not unconfirmed
    ):
        open_items: list[dict[str, Any]] = []
        open_handle: JSHandle | None = None
        if check_lists and not is_search:
            open_items, open_handle, _, _ = form_lists.find_offers(
                page, target, None, is_aria=is_aria, wait_for_plain=False
            )
        try:
            if not open_items:
                invalid, _ = _validation(target)
                if not invalid:
                    rec = CheckRecord(
                        result_index, label, by_number, el, value, input_type, is_phone, "text"
                    )
                    return "already right", f"already holds {held_before[:120]!r}", rec
            else:
                picked = _pick_from_items(b, page, el, target, value, open_items, open_handle)
                if picked:
                    b.unconfirmed_fields.pop(el.token, None)
                    rec = CheckRecord(
                        result_index,
                        label,
                        by_number,
                        el,
                        picked[1],
                        input_type,
                        is_phone,
                        "choice",
                    )
                    return "filled", picked[0], rec
        finally:
            if open_handle is not None:
                open_handle.dispose()

    before_handle: JSHandle | None = None
    try:
        if unconfirmed and held_before and form_values.flat(held_before) == form_values.flat(value):
            open_items, open_handle, _, _ = form_lists.find_offers(
                page, target, None, is_aria=is_aria, wait_for_plain=False
            )
            if open_items:
                try:
                    picked = _pick_from_items(b, page, el, target, value, open_items, open_handle)
                    if picked:
                        b.unconfirmed_fields.pop(el.token, None)
                        rec = CheckRecord(
                            result_index,
                            label,
                            by_number,
                            el,
                            picked[1],
                            input_type,
                            is_phone,
                            "choice",
                        )
                        return "filled", picked[0], rec
                finally:
                    if open_handle is not None:
                        open_handle.dispose()
            elif open_handle is not None:
                open_handle.dispose()
            # Clear first, then capture the snapshot so pre-existing buttons never count as a list.
            target.fill("", timeout=TIMEOUT_MS)
        if check_lists:
            before_handle = form_lists.snapshot_lists(target)
        target.fill(value, timeout=TIMEOUT_MS)
        if check_lists:
            if is_search:
                items, handle, _, _ = form_lists.find_offers(
                    page, target, before_handle, is_aria=is_aria, wait_for_plain=True
                )
                if handle is not None:
                    handle.dispose()
                held_search = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
                suffix = "; suggestions are open" if items else ""
                rec = CheckRecord(
                    result_index, label, by_number, el, value, input_type, is_phone, "text"
                )
                return "filled", f"now holds {held_search[:120]!r}{suffix}", rec
            picked = _offered(b, page, el, target, value, before_handle, is_aria=is_aria)
            if picked:
                b.unconfirmed_fields.pop(el.token, None)
                rec = CheckRecord(
                    result_index, label, by_number, el, picked[1], input_type, is_phone, "choice"
                )
                return "filled", picked[0], rec
    finally:
        if before_handle is not None:
            before_handle.dispose()

    held = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
    invalid, v_reason = _validation(target)
    if invalid and v_reason:
        raise Stop(v_reason, kind="VERIFICATION_FAILED")
    if not form_values.values_match(input_type, held, value, is_phone=is_phone):
        shown = b.veil.held(held, page.url)
        reason = f"it shows {shown[:120]!r} instead of {value[:120]!r}"
        if v_reason:
            reason = f"{v_reason} ({reason})"
        raise Stop(reason, kind="VERIFICATION_FAILED")
    if invalid:
        raise Stop("the page marked this field invalid.", kind="VERIFICATION_FAILED")
    rec = CheckRecord(result_index, label, by_number, el, value, input_type, is_phone, "text")
    return "filled", f"now holds {held[:120]!r}", rec


def _select(
    target: Locator,
    label: str,
    by_number: bool,
    el: Element,
    text: str,
    result_index: int,
) -> tuple[str, str, CheckRecord]:
    option = the_option(target, text)
    if option is None:
        raise Stop(f"it does not offer {text!r}. {offers(target)}", kind="NEEDS_SELECTION")
    rec = CheckRecord(result_index, label, by_number, el, option, "", False, "select")
    if not choose(target, option):
        return "already right", f"already holds {option!r}", rec
    return "filled", f"now holds {option!r}", rec


def _options(target: Locator) -> list[str]:
    return [str(t).strip() for t in target.locator("option").all_inner_texts()]


def offers(target: Locator) -> str:
    """What a list has to choose from, in one sentence."""
    options = [t for t in _options(target) if t]
    more = len(options) - MAX_OFFERED
    tail = f" and {more} more" if more > 0 else ""
    return f"It offers: {', '.join(options[:MAX_OFFERED])}{tail}"


def the_option(target: Locator, text: str) -> str | None:
    """The one option of a list that reads ``text``, as the page writes it."""
    same = [t for t in _options(target) if form_values.flat(t) == form_values.flat(text)]
    return same[0] if len(same) == 1 else None


def choose(target: Locator, option: str) -> bool:
    """Choose ``option`` in a list and check that it stayed. False when it was chosen already."""
    current = str(target.evaluate("e => e.selectedOptions[0]?.label || ''", timeout=CHECK_MS) or "")
    if form_values.flat(current) == form_values.flat(option):
        return False
    target.select_option(label=option, timeout=TIMEOUT_MS)
    if target.evaluate("e => e.selectedOptions[0]?.label", timeout=CHECK_MS) != option:
        raise Stop(
            "the selected option did not stick. Check the field before continuing.",
            kind="VERIFICATION_FAILED",
        )
    return True


def _pick_from_items(
    b: BrowserRunner,
    page: Page,
    el: Element,
    target: Locator,
    text: str,
    items: list[dict[str, Any]],
    handle: JSHandle | None,
) -> tuple[str, str] | None:
    """Choose only an exact match or a single match that starts with the typed text."""
    wanted_flat = form_values.flat(text)
    exact_idx = [
        i
        for i, item in enumerate(items)
        if form_values.flat(str(item.get("text") or "")) == wanted_flat
    ]
    chosen_idx: int | None = None
    if len(exact_idx) == 1:
        chosen_idx = exact_idx[0]
    elif (
        len(items) == 1
        and wanted_flat
        and form_values.flat(str(items[0].get("text") or "")).startswith(wanted_flat)
    ):
        chosen_idx = 0

    if chosen_idx is not None and handle is not None:
        chosen_text = str(items[chosen_idx].get("text") or "")
        option_handle = handle.evaluate_handle("(x, i) => x.els[i]", chosen_idx)
        option_el = option_handle.as_element()
        if option_el is None:
            option_handle.dispose()
            raise Stop("the matching choice disappeared before clicking.", kind="STALE_STATE")
        try:
            before_held = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
            disabled = set(target.evaluate(_DISABLED_ACTIONS, timeout=CHECK_MS))
            hidden_before = target.evaluate(_HIDDEN_VALUES, timeout=CHECK_MS)
            option_el.click(timeout=TIMEOUT_MS)
            for delay in (100, 250, 500):
                page.wait_for_timeout(delay)
                held = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
                if (
                    form_values.values_match("", held, chosen_text)
                    and target.get_attribute("aria-invalid") != "true"
                ):
                    selected = False
                    closed = False
                    try:
                        attached = bool(option_el.evaluate("e => e.isConnected"))
                        if attached:
                            selected = option_el.get_attribute("aria-selected") == "true"
                            vis = option_el.is_visible()
                        else:
                            vis = False
                        closed = not vis and target.get_attribute("aria-expanded") != "true"
                    except Error:
                        closed = target.get_attribute("aria-expanded") != "true"
                    hidden_after = target.evaluate(_HIDDEN_VALUES, timeout=CHECK_MS)
                    hidden_changed = hidden_after != hidden_before
                    enabled = False
                    if closed and disabled:
                        current = form_lists.read_view(b, page)
                        enabled = any(
                            e.token in disabled and e.role == "button" and not e.off
                            for e in current.all_elements
                        )
                    if selected or (
                        closed
                        and (not disabled or held != before_held or enabled or hidden_changed)
                    ):
                        return f"chose {chosen_text!r}", chosen_text
            raise Stop(
                "choice not confirmed. Check this field before proceeding. Do not submit.",
                kind="VERIFICATION_FAILED",
            )
        finally:
            option_handle.dispose()

    listed, offered_tokens = form_lists.offer_choices(b, page, items, handle, owner=el)
    b.unconfirmed_fields[el.token] = offered_tokens
    raise Stop(
        f"typed, but not chosen; this field does not count yet. Click the right one of:\n{listed}",
        kind="NEEDS_SELECTION",
    )


def _offered(
    b: BrowserRunner,
    page: Page,
    el: Element,
    target: Locator,
    text: str,
    before_handle: JSHandle | None,
    *,
    is_aria: bool,
) -> tuple[str, str] | None:
    if not text.strip():
        return None
    items, handle, aria_owned, expanded = form_lists.find_offers(
        page, target, before_handle, is_aria=is_aria, wait_for_plain=True
    )
    try:
        if not items:
            if aria_owned or expanded:
                b.unconfirmed_fields.setdefault(el.token, set())
                raise Stop(
                    "text entered, but no matching choice appeared. "
                    "Check the list before proceeding.",
                    kind="NEEDS_SELECTION",
                )
            return None
        return _pick_from_items(b, page, el, target, text, items, handle)
    finally:
        if handle is not None:
            handle.dispose()
