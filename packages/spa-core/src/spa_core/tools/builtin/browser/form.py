"""``browser_fill``: several fields of a page in one step, each one checked (ADR-0069, ADR-0076).

Filling a form one field per step costs a model step for each. Every field is answered in order:
``filled``, ``already right`` (nothing typed, no input event), ``refused`` (with the page's own
reason or why SPA cannot fill it), or ``not found`` (with up to five closest field names).
Dates, times and numbers are accepted only when unambiguous and compared against what the page
really holds. In a suggestion list (with or without ARIA), only an exact or single match is
chosen; otherwise the choices are returned with their numbers and the field does not count yet.
Enter is never pressed, and the button that finishes the form stays a call of its own."""

from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from playwright.sync_api import Error, JSHandle, Locator, Page
from playwright.sync_api import TimeoutError as PageTimeout

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView, StaleRead
from spa_core.shared.text import shield
from spa_core.shared.urls import host_of
from spa_core.tools.base import ErrorKind, NeedsUser, ToolFailed
from spa_core.tools.builtin.browser.runner import BrowserRunner

FIELDS = ("textbox", "searchbox", "combobox", "spinbutton", "checkbox", "radio", "switch")
TICKED = ("checkbox", "radio", "switch")
YES = ("yes", "true", "on", "checked", "ticked")
NO = ("no", "false", "off", "not checked", "unchecked", "not ticked")
TIMEOUT_MS = 5_000
CHECK_MS = 2_000
ARIA_DELAYS_MS = (100, 150, 250, 300, 400, 400)  # up to 1.6s for ARIA/combobox lists
PLAIN_DELAYS_MS = (100, 150, 250, 350)  # up to 0.85s for plain text inputs
NO_LIST_TYPES = frozenset(
    {
        "date",
        "time",
        "datetime-local",
        "month",
        "week",
        "number",
        "email",
        "url",
        "tel",
        "range",
        "color",
    }
)
HELD = "e => e.value ?? e.innerText ?? ''"
IS_SELECT = "e => e.tagName === 'SELECT'"
IS_CHECKED = "e => e.tagName === 'INPUT' ? !!e.checked : e.getAttribute('aria-checked') === 'true'"
LABEL_DRAWN_STATE = """e => {
    if (e.tagName !== 'INPUT' || !['checkbox', 'radio'].includes(e.type)) {
        return { labelDrawn: false, labelVisible: false };
    }
    const labels = e.labels ? Array.from(e.labels) : [];
    if (!labels.length) return { labelDrawn: false, labelVisible: false };
    const r = e.getBoundingClientRect();
    const st = getComputedStyle(e);
    const hidden = r.width <= 2 || r.height <= 2 ||
        st.display === 'none' || st.visibility === 'hidden' ||
        parseFloat(st.opacity) === 0 ||
        (st.clip && st.clip !== 'auto' && st.clip !== 'none');
    if (!hidden) return { labelDrawn: false, labelVisible: true };
    const root = e.getRootNode && e.getRootNode().elementFromPoint ? e.getRootNode() : document;
    const vis = labels.some(l => {
        const ls = getComputedStyle(l);
        if (ls.display === 'none' || ls.visibility === 'hidden' || parseFloat(ls.opacity) === 0) {
            return false;
        }
        let lr = l.getBoundingClientRect();
        if (lr.width < 1 || lr.height < 1) return false;
        if (lr.bottom <= 0 || lr.top >= innerHeight || lr.right <= 0 || lr.left >= innerWidth) {
            l.scrollIntoView({ block: 'nearest' });
            lr = l.getBoundingClientRect();
        }
        const x = Math.min(Math.max(lr.left + lr.width / 2, 0), innerWidth - 1);
        const y = Math.min(Math.max(lr.top + lr.height / 2, 0), innerHeight - 1);
        const top = root.elementFromPoint(x, y);
        return !!top && (top === l || l.contains(top) || top.contains(l));
    });
    return { labelDrawn: true, labelVisible: vis };
}"""
IS_ARIA_COMBO = """e => {
    const role = (e.getAttribute('role') || '').toLowerCase();
    return role === 'combobox' ||
        !!e.getAttribute('aria-controls') ||
        !!e.getAttribute('aria-owns') ||
        !!e.getAttribute('aria-autocomplete') ||
        e.getAttribute('aria-expanded') === 'true';
}"""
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
# Capture visible suggestion containers before typing so only newly opened/changed lists count.
BEFORE_LISTS = """target => {
    const isVis = el => {
        if (!el || !el.getClientRects || !el.getClientRects().length) return false;
        const st = getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' ||
            st.visibility === 'collapse') return false;
        if (parseFloat(st.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    };
    const sigOf = c => {
        const items = c.querySelectorAll('[role=option],[role=menuitem],li,button,a[href]');
        if (items.length) {
            return Array.from(items).filter(isVis).slice(0, 40)
                .map(x => (x.textContent || '').replace(/\\s+/g, ' ').trim()).join('\\x00');
        }
        return (c.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 200);
    };
    const containers = new Map();
    const candidates = document.querySelectorAll('[role=listbox],[role=menu],ul,ol,[popover]');
    for (const c of candidates) {
        if (isVis(c)) containers.set(c, sigOf(c));
    }
    const label = target.closest('label');
    for (const anchor of [target, label]) {
        if (!anchor) continue;
        for (const sib of [anchor.nextElementSibling, anchor.previousElementSibling]) {
            if (sib && isVis(sib) && !containers.has(sib)) containers.set(sib, sigOf(sib));
        }
    }
    for (const c of document.body ? document.body.children : []) {
        if (isVis(c) && !containers.has(c)) {
            const st = getComputedStyle(c);
            if (st.position === 'fixed' || st.position === 'absolute') {
                containers.set(c, sigOf(c));
            }
        }
    }
    return { containers };
}"""
# Find visible suggestion options that belong to `target`, with or without ARIA marks.
FIND_OFFERS = """(target, before) => {
    const isVis = el => {
        if (!el || !el.getClientRects || !el.getClientRects().length) return false;
        const st = getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' ||
            st.visibility === 'collapse') return false;
        if (parseFloat(st.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    };
    const clean = s => String(s || '').replace(/\\s+/g, ' ').trim();
    const disabled = el => !!el.disabled || el.getAttribute('aria-disabled') === 'true';
    const rootNode = target.getRootNode ? target.getRootNode() : null;
    const root = rootNode && rootNode.querySelectorAll ? rootNode : document;
    const expanded = target.getAttribute('aria-expanded') === 'true';
    const isField = el => {
        const tag = el.tagName.toLowerCase();
        if (tag === 'textarea' || tag === 'select') return true;
        if (tag === 'input') {
            const skip = ['hidden','checkbox','radio','submit','button','reset','image','file'];
            return !skip.includes(el.type);
        }
        const role = (el.getAttribute('role') || '').toLowerCase();
        return role === 'combobox' || role === 'searchbox' || el.isContentEditable;
    };
    const sigOf = c => {
        const items = c.querySelectorAll('[role=option],[role=menuitem],li,button,a[href]');
        if (items.length) {
            return Array.from(items).filter(isVis).slice(0, 40)
                .map(x => clean(x.textContent)).join('\\x00');
        }
        return clean(c.textContent).slice(0, 200);
    };
    const extractItems = c => {
        let found = Array.from(c.querySelectorAll(
            '[role=option],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox]'
        )).filter(el => isVis(el) && !disabled(el) && clean(el.textContent));
        if (!found.length) {
            found = Array.from(c.querySelectorAll('button,a[href]'))
                .filter(el => isVis(el) && !disabled(el) && clean(el.textContent));
        }
        if (!found.length) {
            found = Array.from(c.querySelectorAll('li'))
                .filter(el => isVis(el) && !disabled(el) && clean(el.textContent) &&
                    !el.querySelector('button,a[href],[role=option],[role=menuitem]'));
        }
        if (!found.length) {
            found = Array.from(c.children).filter(el => {
                if (!isVis(el) || disabled(el)) return false;
                const t = clean(el.textContent);
                if (!t || t.length > 160) return false;
                const st = getComputedStyle(el);
                return st.cursor === 'pointer' || el.hasAttribute('onclick') ||
                    el.hasAttribute('tabindex') || el.getAttribute('role') === 'option';
            });
        }
        return found.slice(0, 30);
    };

    const ownerAttr = (target.getAttribute('aria-controls') || '') + ' ' +
        (target.getAttribute('aria-owns') || '');
    const ownerIds = ownerAttr.trim().split(/\\s+/).filter(Boolean);
    if (ownerIds.length) {
        const els = [];
        for (const id of ownerIds) {
            const c = root.getElementById ? root.getElementById(id) : document.getElementById(id);
            if (!c || !isVis(c)) continue;
            for (const item of extractItems(c)) {
                if (!els.includes(item)) els.push(item);
            }
        }
        const meta = {
            ariaOwned: true,
            expanded,
            pending: expanded && els.length === 0,
            items: els.map(el => ({
                text: clean(el.textContent),
                token: el.getAttribute('data-spa-n') || '',
            })),
        };
        return { meta, els };
    }

    // No explicit ARIA ownership on target: never steal another widget's owned list.
    const otherOwned = new Set();
    for (const el of root.querySelectorAll('[aria-controls],[aria-owns]')) {
        if (el === target) continue;
        const ids = ((el.getAttribute('aria-controls') || '') + ' ' +
            (el.getAttribute('aria-owns') || '')).trim().split(/\\s+/).filter(Boolean);
        for (const id of ids) {
            const c = root.getElementById ? root.getElementById(id) : document.getElementById(id);
            if (c) otherOwned.add(c);
        }
    }
    const isOwnedByOther = c => {
        for (const oc of otherOwned) {
            if (oc === c || oc.contains(c) || c.contains(oc)) return true;
        }
        return false;
    };
    const otherInputs = Array.from(root.querySelectorAll(
        'input,textarea,select,[role=combobox],[role=searchbox],[contenteditable=true]'
    )).filter(el => el !== target && isField(el) && isVis(el));
    const tr = target.getBoundingClientRect();
    const skipTags = new Set(['script', 'style', 'template', 'br', 'hr']);
    const isSkipNode = el => skipTags.has(el.tagName.toLowerCase()) ||
        (el.tagName.toLowerCase() === 'input' && el.type === 'hidden');
    const hasField = el => {
        if (el === target || el.contains(target)) return true;
        if (isField(el)) return true;
        const sel = 'input,textarea,select,[role=combobox],[role=searchbox]';
        return Array.from(el.querySelectorAll(sel))
            .some(x => isField(x) && isVis(x));
    };
    const isDirectSibling = c => {
        const label = target.closest('label');
        const anchors = [target];
        const inLabel = label
            ? Array.from(label.querySelectorAll('input,textarea,select')).filter(isField).length
            : 0;
        if (label && inLabel === 1) {
            anchors.push(label);
        }
        for (const anchor of anchors) {
            for (const dir of ['nextElementSibling', 'previousElementSibling']) {
                let sib = anchor[dir];
                while (sib && isSkipNode(sib)) sib = sib[dir];
                if (sib === c) return true;
            }
        }
        return false;
    };
    const inSingleInputWrapper = c => {
        let p = target.parentElement;
        for (let depth = 0; p && depth < 4; depth++, p = p.parentElement) {
            const tag = p.tagName.toLowerCase();
            if (tag === 'body' || tag === 'html' || tag === 'main') break;
            if (otherInputs.some(inp => p.contains(inp))) break;
            if (p.contains(c)) return true;
        }
        return false;
    };
    const distToRect = (r, a) => {
        const dx = Math.max(0, a.left - r.right, r.left - a.right);
        const dy = Math.min(Math.abs(r.top - a.bottom), Math.abs(a.top - r.bottom));
        return dx * 2 + dy;
    };
    const isFloatingNear = c => {
        const st = getComputedStyle(c);
        const isPopover = () => {
            try { return !!(c.matches && c.matches(':popover-open')); } catch (_) { return false; }
        };
        const floating = st.position === 'fixed' || st.position === 'absolute' || isPopover();
        if (!floating) return false;
        const r = c.getBoundingClientRect();
        const overlapX = r.right > tr.left - 24 && r.left < tr.right + 24;
        const vGap = Math.min(Math.abs(r.top - tr.bottom), Math.abs(tr.top - r.bottom));
        if (!overlapX || vGap > 40) return false;
        const mine = distToRect(r, tr);
        return otherInputs.every(inp => mine < distToRect(r, inp.getBoundingClientRect()));
    };

    const pool = new Set(root.querySelectorAll('[role=listbox],[role=menu],ul,ol,[popover]'));
    const label = target.closest('label');
    for (const anchor of [target, label]) {
        if (!anchor) continue;
        for (const sib of [anchor.nextElementSibling, anchor.previousElementSibling]) {
            if (sib && !isSkipNode(sib)) pool.add(sib);
        }
    }
    let wp = target.parentElement;
    for (let d = 0; wp && d < 3; d++, wp = wp.parentElement) {
        const tag = wp.tagName.toLowerCase();
        if (tag === 'body' || tag === 'html' || tag === 'main') break;
        if (otherInputs.some(inp => wp.contains(inp))) break;
        for (const child of wp.children) {
            if (child !== target && !child.contains(target)) pool.add(child);
        }
    }
    if (document.body) {
        for (const child of document.body.children) {
            if (child !== target && !child.contains(target)) pool.add(child);
        }
    }

    const beforeMap = before && before.containers ? before.containers : new Map();
    const matched = [];
    for (const c of pool) {
        if (!isVis(c) || isOwnedByOther(c) || hasField(c)) continue;
        const sig = sigOf(c);
        const changed = !beforeMap.has(c) || beforeMap.get(c) !== sig;
        const role = (c.getAttribute('role') || '').toLowerCase();
        const isAriaList = role === 'listbox' || role === 'menu';
        const sib = isDirectSibling(c);
        const wrap = inSingleInputWrapper(c);
        const floatNear = isFloatingNear(c);
        if (!sib && !wrap && !floatNear) continue;
        // Require a non-ARIA container to be new/changed so static bullet lists never trigger.
        if (!isAriaList && !changed) continue;
        if (floatNear && !sib && !wrap && !changed) continue;
        const els = extractItems(c);
        if (!els.length) continue;
        const score = (isAriaList ? 4 : 0) + (changed ? 4 : 0) + (sib ? 2 : 0) + (wrap ? 1 : 0);
        matched.push({ c, els, score });
    }
    matched.sort((a, b) => b.score - a.score);
    const els = matched.length ? matched[0].els : [];
    const meta = {
        ariaOwned: false,
        expanded,
        pending: expanded && els.length === 0,
        items: els.map(el => ({
            text: clean(el.textContent),
            token: el.getAttribute('data-spa-n') || '',
        })),
    };
    return { meta, els };
}"""

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}  # fmt: skip
_ISO_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_DMY_DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")
_SHORT_DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})$")
_MONTH_FIRST = re.compile(r"^([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$")
_DAY_FIRST = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]+)\.?,?[\s\-]+(\d{4})$")
_YEAR_MONTH_DAY = re.compile(r"^(\d{4})[\s\-]+([A-Za-z]+)\.?[\s\-]+(\d{1,2})(?:st|nd|rd|th)?$")
_TIME_24 = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_TIME_12 = re.compile(r"^(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*([ap])\.?\s*m\.?$", re.IGNORECASE)
_PLAIN_NUM = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_COMMA_NUM = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_PHONE_CHARS = re.compile(r"^[\d\s()+\-./]+$")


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


def _lookup(view: PageView, label: str) -> tuple[Element | None, str, ErrorKind, list[str]]:
    """Find one field in ``view.all_elements`` or return ``(None, reason, kind, closest)``."""
    fields = _fillable(view)
    clean = label.strip("[]\"' ").casefold()
    named = [e for e in fields if e.name.strip().casefold() == clean]
    if not named and clean.isdecimal():
        named = [e for e in fields if e.n == int(clean)]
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
    el, reason, kind, _ = _lookup(b.current, label)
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


def _make_date(year: int, month: int, day: int, raw: str) -> tuple[str | None, str]:
    try:
        return dt.date(year, month, day).isoformat(), ""
    except ValueError:
        return None, f"invalid date {raw!r}; use YYYY-MM-DD."


def parse_date(raw: str) -> tuple[str | None, str]:
    """Parse an unambiguous date into YYYY-MM-DD without guessing from page language."""
    s = raw.strip()
    if m := _ISO_DATE.match(s):
        return _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)), raw)
    if m := _MONTH_FIRST.match(s):
        month = _MONTHS.get(m.group(1).casefold())
        if month is not None:
            return _make_date(int(m.group(3)), month, int(m.group(2)), raw)
    if m := _DAY_FIRST.match(s):
        month = _MONTHS.get(m.group(2).casefold())
        if month is not None:
            return _make_date(int(m.group(3)), month, int(m.group(1)), raw)
    if m := _YEAR_MONTH_DAY.match(s):
        month = _MONTHS.get(m.group(2).casefold())
        if month is not None:
            return _make_date(int(m.group(1)), month, int(m.group(3)), raw)
    if m := _DMY_DATE.match(s):
        a, b_num, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 and 1 <= b_num <= 12:
            return _make_date(y, b_num, a, raw)
        if b_num > 12 and 1 <= a <= 12:
            return _make_date(y, a, b_num, raw)
        if a == b_num and 1 <= a <= 12:
            return _make_date(y, a, b_num, raw)
        if 1 <= a <= 12 and 1 <= b_num <= 12:
            return (
                None,
                f"ambiguous date {raw!r}; use YYYY-MM-DD "
                f"(e.g. {y}-{a:02d}-{b_num:02d} or {y}-{b_num:02d}-{a:02d}).",
            )
        return None, f"invalid date {raw!r}; use YYYY-MM-DD."
    if m := _SHORT_DATE.match(s):
        return None, f"ambiguous date {raw!r}; use YYYY-MM-DD."
    return None, f"could not read date {raw!r}; use YYYY-MM-DD."


def parse_time(raw: str) -> tuple[str | None, str]:
    """Parse a time into HH:MM or HH:MM:SS."""
    s = raw.strip()
    if m := _TIME_12.match(s):
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        second = int(m.group(3) or 0) if m.group(3) is not None else None
        if not (1 <= hour <= 12 and 0 <= minute <= 59 and (second is None or 0 <= second <= 59)):
            return None, f"invalid time {raw!r}; use HH:MM (24-hour)."
        ampm = m.group(4).casefold()
        if ampm == "a":
            hour = 0 if hour == 12 else hour
        elif hour != 12:
            hour += 12
        return (
            f"{hour:02d}:{minute:02d}"
            if second is None
            else f"{hour:02d}:{minute:02d}:{second:02d}",
            "",
        )
    if m := _TIME_24.match(s):
        hour = int(m.group(1))
        minute = int(m.group(2))
        second = int(m.group(3)) if m.group(3) is not None else None
        if not (0 <= hour <= 23 and 0 <= minute <= 59 and (second is None or 0 <= second <= 59)):
            return None, f"invalid time {raw!r}; use HH:MM (24-hour)."
        return (
            f"{hour:02d}:{minute:02d}"
            if second is None
            else f"{hour:02d}:{minute:02d}:{second:02d}",
            "",
        )
    return None, f"could not read time {raw!r}; use HH:MM (24-hour)."


def parse_datetime(raw: str) -> tuple[str | None, str]:
    """Parse an unambiguous datetime into YYYY-MM-DDTHH:MM(:SS)."""
    s = raw.strip()
    if "T" in s:
        d_part, t_part = s.split("T", 1)
    elif m := re.match(
        r"^(.+?)\s+(\d{1,2}(?::\d{2}){0,2}(?:\s*[ap]\.?\s*m\.?)?)$", s, re.IGNORECASE
    ):
        d_part, t_part = m.group(1), m.group(2)
    else:
        return None, f"could not read date and time {raw!r}; use YYYY-MM-DDTHH:MM."
    date_val, d_err = parse_date(d_part)
    if date_val is None:
        return None, d_err
    time_val, t_err = parse_time(t_part)
    if time_val is None:
        return None, t_err
    return f"{date_val}T{time_val}", ""


def parse_number(raw: str) -> tuple[str | None, str]:
    """Parse a number, allowing unambiguous thousands commas (e.g. 1,234.50)."""
    s = raw.strip()
    if _PLAIN_NUM.match(s):
        return s.lstrip("+"), ""
    if _COMMA_NUM.match(s):
        return s.replace(",", "").lstrip("+"), ""
    if "," in s:
        return None, f"ambiguous number {raw!r}; use '.' for decimals and no comma (e.g. 12.50)."
    return None, f"not a valid number {raw!r}; enter a plain number (e.g. 1234.56)."


def _time_tuple(val: str) -> tuple[int, int, int] | None:
    m = _TIME_24.match(val.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def _phone_key(val: str) -> tuple[bool, str] | None:
    s = val.strip()
    if not s or not _PHONE_CHARS.match(s):
        return None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) < 7:
        return None
    return s.startswith("+"), digits


def values_match(input_type: str, held: str, expected: str, *, is_phone: bool = False) -> bool:
    """Compare what the page holds against what we intended to put in."""
    h = held.strip()
    e = expected.strip()
    if input_type == "date":
        return h == e
    if input_type == "time":
        ht, et = _time_tuple(h), _time_tuple(e)
        return ht is not None and ht == et
    if input_type == "datetime-local":
        if "T" not in h or "T" not in e:
            return h == e
        hd, ht_s = h.split("T", 1)
        ed, et_s = e.split("T", 1)
        return hd == ed and _time_tuple(ht_s) == _time_tuple(et_s)
    if input_type == "number":
        try:
            return Decimal(h) == Decimal(e)
        except InvalidOperation:
            return False
    if _flat(h) == _flat(e):
        return True
    if is_phone or (_phone_key(h) is not None and _phone_key(e) is not None):
        hp, ep = _phone_key(h), _phone_key(e)
        if hp is not None and ep is not None:
            return hp[1] == ep[1] and (not ep[0] or hp[0])
    return False


def _normalize(input_type: str, text: str) -> tuple[str | None, str]:
    if not text.strip():
        return text, ""
    if input_type == "date":
        return parse_date(text)
    if input_type == "time":
        return parse_time(text)
    if input_type == "datetime-local":
        return parse_datetime(text)
    if input_type == "number":
        return parse_number(text)
    return text, ""


def _validation(target: Locator) -> tuple[bool, str]:
    try:
        raw = target.evaluate(VALIDATION_STATE, timeout=CHECK_MS)
    except Error:
        return False, ""
    if not isinstance(raw, dict):
        return False, ""
    return bool(raw.get("invalid")), str(raw.get("reason") or "").strip()


def snapshot_lists(target: Locator) -> JSHandle | None:
    """Capture visible suggestion containers before typing so only new/changed ones count."""
    try:
        return target.evaluate_handle(BEFORE_LISTS)
    except Error:
        return None


def find_offers(
    b: BrowserRunner,
    page: Page,
    target: Locator,
    before: JSHandle | None,
    *,
    is_aria: bool,
    wait_for_plain: bool = True,
) -> tuple[list[dict[str, Any]], JSHandle | None, bool, bool]:
    """Poll for a suggestion list belonging to ``target``.

    Returns ``(items, handle, aria_owned, expanded)``. Caller must dispose ``handle``.
    """
    delays = ARIA_DELAYS_MS if is_aria else (PLAIN_DELAYS_MS if wait_for_plain else ())
    best_items: list[dict[str, Any]] = []
    best_handle: JSHandle | None = None
    aria_owned = False
    expanded = False

    def probe() -> tuple[list[dict[str, Any]], JSHandle, bool, bool]:
        handle = target.evaluate_handle(FIND_OFFERS, before)
        meta = handle.evaluate("x => x.meta")
        raw_items = meta.get("items") if isinstance(meta, dict) else None
        items: list[dict[str, Any]] = list(raw_items) if isinstance(raw_items, list) else []
        owned = bool(meta.get("ariaOwned")) if isinstance(meta, dict) else False
        exp = bool(meta.get("expanded")) if isinstance(meta, dict) else False
        return items, handle, owned, exp

    def check_once() -> bool:
        nonlocal best_items, best_handle, aria_owned, expanded
        try:
            items, handle, owned, exp = probe()
        except Error:
            return False
        aria_owned = owned
        expanded = exp
        if items:
            if best_handle is not None:
                best_handle.dispose()
            best_items, best_handle = items, handle
            return True
        handle.dispose()
        return False

    if check_once():
        return best_items, best_handle, aria_owned, expanded
    schedule = list(delays)
    i = 0
    while i < len(schedule):
        page.wait_for_timeout(schedule[i])
        i += 1
        if check_once():
            return best_items, best_handle, aria_owned, expanded
        if expanded and i == len(schedule) and not is_aria:
            schedule.extend((400, 400))
    return best_items, best_handle, aria_owned, expanded


def offer_choices(
    b: BrowserRunner,
    page: Page,
    items: list[dict[str, Any]],
    handle: JSHandle | None = None,
    limit: int = 8,
) -> str:
    """Read the page so new options have ``[n]`` numbers, then format them."""
    view = _read(b, page)
    tokens: list[str] = []
    if handle is not None:
        try:
            got = handle.evaluate("x => x.els.map(e => e.getAttribute('data-spa-n') || '')")
            if isinstance(got, list):
                tokens = [str(t or "") for t in got]
        except Error:
            tokens = []
    by_token = {e.token: e for e in (view.all_elements or view.elements) if e.token}
    lines: list[str] = []
    for idx, item in enumerate(items[:limit]):
        tok = tokens[idx] if idx < len(tokens) and tokens[idx] else str(item.get("token") or "")
        el = by_token.get(tok) if tok else None
        if el is not None:
            lines.append(reader.line(el))
        else:
            lines.append(f'option "{item.get("text") or ""}"')
    return "\n".join(lines)


def _page_epoch(page: Page) -> str:
    try:
        return str(page.evaluate("() => window.__spaEpoch || ''") or "")
    except Error:
        return ""


def _summary_kind(results: list[FieldResult], stopped_by_change: bool) -> ErrorKind:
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
    stopped_by_change: bool,
    reason: str = "",
) -> ToolFailed:
    done = [r for r in results if r.status in ("filled", "already right")]
    failed = [r for r in results if r.status in ("refused", "not found")]
    head = (
        f"Stopped after changing the page ({reason})."
        if stopped_by_change and reason
        else f"Filled {len(done)} of {len(results) + len(not_tried)} fields."
    )
    parts = [head, *(r.line() for r in results)]
    if done:
        parts.append(
            "Already filled in and checked, do not repeat these:\n"
            + "\n".join(f"- {r.label}: {r.detail}" for r in done)
        )
    if not_tried:
        parts.append("Not tried yet: " + ", ".join(f"'{n}'" for n in not_tried) + ".")
    target = failed[0].label if failed else (not_tried[0] if not_tried else "")
    return ToolFailed(
        "\n".join(parts),
        kind=_summary_kind(results, stopped_by_change),
        target=target,
    )


def fill(b: BrowserRunner, page: Page, texts: dict[str, str]) -> str:
    before_view = b.current
    if before_view is None:
        raise ToolFailed("Error: read the page first (browser_read).", kind="STALE_STATE")
    start_url = page.url
    start_epoch = _page_epoch(page)
    notes_start = len(b.notes)
    results: list[FieldResult] = []
    keys = list(texts)
    stopped_by_change = False
    stop_reason = ""

    for idx, label in enumerate(keys):
        text = texts[label]
        el, reason, miss_kind, _ = _lookup(before_view, label)
        if el is None:
            status = "not found" if miss_kind == "NOT_FOUND" else "refused"
            results.append(FieldResult(label, status, reason, miss_kind))
            continue
        try:
            target = b.locate_target(page, {"n": el.n})
        except StaleRead as exc:
            results.append(
                FieldResult(label, "refused", "the page replaced this field", "STALE_STATE")
            )
            stopped_by_change = True
            stop_reason = exc.why
            not_tried = keys[idx + 1 :]
            raise _fail_summary(
                results, not_tried, stopped_by_change=True, reason=stop_reason
            ) from exc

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
            status, detail = _one(b, page, el, target, text)
            results.append(FieldResult(label, status, detail))
        except NeedsUser:
            raise
        except Stop as exc:
            results.append(FieldResult(label, "refused", str(exc), exc.kind))
        except PageTimeout as exc:
            if page.url != start_url or _page_epoch(page) != start_epoch:
                stopped_by_change = True
                stop_reason = "a new page loaded"
                raise _fail_summary(
                    results, keys[idx + 1 :], stopped_by_change=True, reason=stop_reason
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
            msg = str(exc).strip().splitlines()[0] if str(exc).strip() else "browser error"
            if (
                page.url != start_url
                or _page_epoch(page) != start_epoch
                or "execution context was destroyed" in msg.casefold()
                or "navigation" in msg.casefold()
            ):
                stopped_by_change = True
                stop_reason = "a new page loaded"
                raise _fail_summary(
                    results, keys[idx + 1 :], stopped_by_change=True, reason=stop_reason
                ) from exc
            results.append(FieldResult(label, "refused", msg, "VERIFICATION_FAILED"))

        # Check whether filling this field changed the document or opened a dialog.
        if page.url != start_url or _page_epoch(page) != start_epoch:
            stopped_by_change = True
            stop_reason = "a new page loaded"
            if idx + 1 < len(keys):
                raise _fail_summary(
                    results, keys[idx + 1 :], stopped_by_change=True, reason=stop_reason
                )
            break
        if len(b.notes) > notes_start:
            stopped_by_change = True
            stop_reason = "a dialog appeared"
            if idx + 1 < len(keys):
                raise _fail_summary(
                    results, keys[idx + 1 :], stopped_by_change=True, reason=stop_reason
                )
            break

    if any(r.status in ("refused", "not found") for r in results) or stopped_by_change:
        raise _fail_summary(results, [], stopped_by_change=stopped_by_change, reason=stop_reason)

    if b.current is not None:
        # What changed is told against the page before the first field; numbers stay used up.
        b.views[id(page)] = replace(before_view, next_n=b.current.next_n)
    return f"Filled in and checked {len(results)} of {len(texts)} fields:\n" + "\n".join(
        r.line() for r in results
    )


def _one(b: BrowserRunner, page: Page, el: Element, target: Locator, text: str) -> tuple[str, str]:
    if el.role in TICKED:
        answer = text.strip().casefold()
        if answer not in YES + NO:
            raise Stop('it takes "yes" or "no".', kind="INVALID_ARGS")
        want = answer in YES
        already = bool(target.evaluate(IS_CHECKED, timeout=CHECK_MS))
        if already == want:
            return "already right", "is checked" if want else "is not checked"
        ld = target.evaluate(LABEL_DRAWN_STATE, timeout=CHECK_MS)
        if isinstance(ld, dict) and ld.get("labelDrawn") and ld.get("labelVisible"):
            target.evaluate("e => e.click()", timeout=TIMEOUT_MS)
        else:
            target.set_checked(want, timeout=TIMEOUT_MS)
        now = bool(target.evaluate(IS_CHECKED, timeout=CHECK_MS))
        if now != want:
            raise Stop("the toggle did not keep the new state.", kind="VERIFICATION_FAILED")
        return "filled", "is checked" if want else "is not checked"

    if target.evaluate(IS_SELECT, timeout=CHECK_MS):
        return _select(target, text)

    input_type = el.input_type or str(
        target.evaluate(
            "e => e.tagName === 'INPUT' ? (e.type || '').toLowerCase() : ''", timeout=CHECK_MS
        )
        or ""
    )
    ac = el.autocomplete.casefold()
    is_phone = input_type == "tel" or "tel" in ac.split()
    value, err = _normalize(input_type, text)
    if value is None:
        raise Stop(err, kind="INVALID_ARGS")

    held_before = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
    expanded_before = target.get_attribute("aria-expanded") == "true"
    if (
        held_before
        and values_match(input_type, held_before, value, is_phone=is_phone)
        and not expanded_before
    ):
        invalid, _ = _validation(target)
        if not invalid:
            return "already right", f"already holds {held_before[:120]!r}"

    is_aria = bool(target.evaluate(IS_ARIA_COMBO, timeout=CHECK_MS))
    check_lists = (
        el.role != "spinbutton"
        and input_type not in NO_LIST_TYPES
        and target.evaluate("e => e.tagName !== 'TEXTAREA'", timeout=CHECK_MS)
    )
    before_handle = snapshot_lists(target) if check_lists else None
    try:
        target.fill(value, timeout=TIMEOUT_MS)
        if check_lists:
            picked = _offered(b, page, target, value, before_handle, is_aria=is_aria)
            if picked:
                return "filled", picked
    finally:
        if before_handle is not None:
            before_handle.dispose()

    held = str(target.evaluate(HELD, timeout=CHECK_MS) or "")
    invalid, v_reason = _validation(target)
    if invalid and v_reason:
        raise Stop(v_reason, kind="VERIFICATION_FAILED")
    if not values_match(input_type, held, value, is_phone=is_phone):
        reason = f"it shows {held[:120]!r} instead of {value[:120]!r}"
        if v_reason:
            reason = f"{v_reason} ({reason})"
        raise Stop(reason, kind="VERIFICATION_FAILED")
    if invalid:
        raise Stop("the page marked this field invalid.", kind="VERIFICATION_FAILED")
    return "filled", f"now holds {held[:120]!r}"


def _select(target: Locator, text: str) -> tuple[str, str]:
    offered = [str(t).strip() for t in target.locator("option").all_inner_texts()]
    same = [t for t in offered if _flat(t) == _flat(text)]
    if len(same) != 1:
        raise Stop(
            f"it does not offer {text!r}. It offers: {', '.join(offered[:20])}",
            kind="NEEDS_SELECTION",
        )
    current = str(target.evaluate("e => e.selectedOptions[0]?.label || ''", timeout=CHECK_MS) or "")
    if _flat(current) == _flat(same[0]):
        return "already right", f"already holds {same[0]!r}"
    target.select_option(label=same[0], timeout=TIMEOUT_MS)
    if target.evaluate("e => e.selectedOptions[0]?.label", timeout=CHECK_MS) != same[0]:
        raise Stop(
            "the selected option did not stick. Check the field before continuing.",
            kind="VERIFICATION_FAILED",
        )
    return "filled", f"now holds {same[0]!r}"


def _offered(
    b: BrowserRunner,
    page: Page,
    target: Locator,
    text: str,
    before_handle: JSHandle | None,
    *,
    is_aria: bool,
) -> str:
    """Choose only an exact or single option belonging to this field, then check commitment."""
    if not text.strip():
        return ""
    items, handle, aria_owned, expanded = find_offers(
        b, page, target, before_handle, is_aria=is_aria, wait_for_plain=True
    )
    try:
        if not items:
            if aria_owned or expanded:
                raise Stop(
                    "text entered, but no matching choice appeared. "
                    "Check the list before proceeding.",
                    kind="NEEDS_SELECTION",
                )
            return ""
        exact_idx = [
            i for i, item in enumerate(items) if _flat(str(item.get("text") or "")) == _flat(text)
        ]
        chosen_idx: int | None = None
        if len(exact_idx) == 1:
            chosen_idx = exact_idx[0]
        elif len(items) == 1:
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
                        values_match("", held, chosen_text)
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
                            current = _read(b, page)
                            enabled = any(
                                e.token in disabled and e.role == "button" and not e.off
                                for e in current.all_elements
                            )
                        if selected or (
                            closed and (held != before_held or enabled or hidden_changed)
                        ):
                            return f"chose {chosen_text!r}"
                raise Stop(
                    "choice not confirmed. Check this field before proceeding. Do not submit.",
                    kind="VERIFICATION_FAILED",
                )
            finally:
                option_handle.dispose()

        listed = offer_choices(b, page, items, handle)
        raise Stop(
            "typed, but not chosen; this field does not count yet. "
            f"Click the right one of:\n{shield(listed)}",
            kind="NEEDS_SELECTION",
        )
    finally:
        if handle is not None:
            handle.dispose()


def _read(b: BrowserRunner, page: Page) -> PageView:
    b.current = b.views[id(page)] = reader.read(page, since=b.current)
    return b.current


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()
