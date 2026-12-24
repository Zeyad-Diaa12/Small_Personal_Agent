"""Suggestion-list detection and numbering for SPA's browser form tools (ADR-0076)."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Error, JSHandle, Locator, Page

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.tools.builtin.browser.runner import BrowserRunner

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
# Shared rule for what counts as a search field. A bare role=combobox is not one.
IS_SEARCH_FIELD_JS = """const isSearchField = e => {
    const tag = e.tagName.toLowerCase();
    if (tag === 'input' && (e.type || '').toLowerCase() === 'search') return true;
    if ((e.getAttribute('role') || '').toLowerCase() === 'searchbox') return true;
    if ((e.getAttribute('enterkeyhint') || '').toLowerCase() === 'search') return true;
    return !!(e.closest && e.closest('search, [role=search]'));
};"""
IS_SEARCH_FIELD = f"e => {{\n{IS_SEARCH_FIELD_JS}\nreturn isSearchField(e);\n}}"
IS_ARIA_COMBO = """e => {
    const role = (e.getAttribute('role') || '').toLowerCase();
    return role === 'combobox' ||
        !!e.getAttribute('aria-controls') ||
        !!e.getAttribute('aria-owns') ||
        !!e.getAttribute('aria-autocomplete') ||
        e.getAttribute('aria-expanded') === 'true';
}"""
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
            items: els.map(el => ({
                text: clean(el.textContent),
                token: el.getAttribute('data-spa-n') || '',
            })),
        };
        return { meta, els };
    }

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
    const hasBefore = !!(before && before.containers);
    const matched = [];
    for (const c of pool) {
        if (!isVis(c) || isOwnedByOther(c) || hasField(c)) continue;
        const sig = sigOf(c);
        const changed = hasBefore && (!beforeMap.has(c) || beforeMap.get(c) !== sig);
        const role = (c.getAttribute('role') || '').toLowerCase();
        const isAriaList = role === 'listbox' || role === 'menu';
        const sib = isDirectSibling(c);
        const wrap = inSingleInputWrapper(c);
        const floatNear = isFloatingNear(c);
        if (!sib && !wrap && !floatNear) continue;
        if (!isAriaList && !changed) {
            if (hasBefore) continue;
            // Without a before snapshot, require interactive suggestion items.
            const rawEls = extractItems(c);
            const interactive = rawEls.some(el => {
                const st = getComputedStyle(el);
                const r = (el.getAttribute('role') || '').toLowerCase();
                return r === 'option' || r === 'menuitem' || st.cursor === 'pointer' ||
                    el.hasAttribute('onclick') || el.tagName.toLowerCase() === 'button';
            });
            if (!interactive) continue;
        }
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
        items: els.map(el => ({
            text: clean(el.textContent),
            token: el.getAttribute('data-spa-n') || '',
        })),
    };
    return { meta, els };
}"""


def snapshot_lists(target: Locator) -> JSHandle | None:
    """Capture visible suggestion containers before typing so only new/changed ones count."""
    try:
        return target.evaluate_handle(BEFORE_LISTS)
    except Error:
        return None


def find_offers(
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


def read_view(b: BrowserRunner, page: Page) -> PageView:
    b.current = b.views[id(page)] = reader.read(page, since=b.current)
    return b.current


def offer_choices(
    b: BrowserRunner,
    page: Page,
    items: list[dict[str, Any]],
    handle: JSHandle | None = None,
    *,
    owner: Element | None = None,
    limit: int = 8,
) -> str:
    """Read the page and ensure every returned suggestion carries a clickable ``[n]`` number."""
    view = read_view(b, page)
    tokens: list[str] = []
    if handle is not None:
        try:
            got = handle.evaluate("x => x.els.map(e => e.getAttribute('data-spa-n') || '')")
            if isinstance(got, list):
                tokens = [str(t or "") for t in got]
        except Error:
            tokens = []
    by_token = {e.token: e for e in (view.all_elements or view.elements) if e.token}
    frame_idx = owner.frame_index if owner is not None else 0
    frame_label = owner.frame if owner is not None else ""
    frame_url = owner.frame_url if owner is not None else ""
    lines: list[str] = []
    for idx, item in enumerate(items[:limit]):
        tok = tokens[idx] if idx < len(tokens) and tokens[idx] else str(item.get("token") or "")
        el = by_token.get(tok) if tok else None
        if el is None and handle is not None and view.epoch:
            n = view.next_n
            tok = f"{view.epoch}:{n}"
            try:
                tagged = bool(
                    handle.evaluate(
                        "(x, args) => { const e = x.els[args.i]; "
                        "if (!e) return false; "
                        "e.setAttribute('data-spa-n', args.t); return true; }",
                        {"i": idx, "t": tok},
                    )
                )
            except Error:
                tagged = False
            if tagged:
                view.next_n = n + 1
                el = Element(
                    n=n,
                    role="option",
                    name=str(item.get("text") or ""),
                    value="",
                    frame=frame_label,
                    kind="",
                    token=tok,
                    frame_index=frame_idx,
                    frame_url=frame_url,
                )
                view.all_elements.append(el)
                view.elements.append(el)
                view.total_controls = len(view.all_elements)
                view._by_n[n] = el
                by_token[tok] = el
        if el is not None:
            lines.append(reader.line(el))
        else:
            lines.append(f'option "{item.get("text") or ""}"')
    return "\n".join(lines)
