"""Page interaction tools for SPA's browser (click, type, select, upload)."""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PageTimeout

from spa_core.integrations.browser import reader
from spa_core.shared import page_signals
from spa_core.shared.text import shield
from spa_core.shared.urls import redact
from spa_core.tools.base import (
    EffectUnknown,
    Tool,
    ToolFailed,
    ToolText,
    object_schema,
    text_param,
    tool,
)
from spa_core.tools.builtin.browser import form, form_lists, form_values
from spa_core.tools.builtin.browser.runner import (
    DOWNLOAD_WAIT_MS,
    IS_DOWNLOAD_LINK,
    NOT_INSTRUCTIONS,
    BrowserRunner,
    number_param,
)

# A click or a fill that cannot happen in this time is blocked by something on the page; a
# 20-second wait per try was what a small model got before (v0.2.0 run, 2026-12-07).
ACT_TIMEOUT_MS = 5_000
# The other fields a person would fill in before sending this field's form; none for a search.
OTHER_FIELDS = (
    "(e, empty) => {\n"
    f"{form_lists.IS_SEARCH_FIELD_JS}\n"
    '  const form = e.form || e.closest("form");\n'
    '  if (!form || form.getAttribute("role") === "search") return [];\n'
    "  if (isSearchField(e)) return [];\n"
    '  const full = (f) => (f.value ?? f.innerText ?? "").trim();\n'
    '  const skip = ["hidden", "submit", "button", "reset", '
    '"image", "checkbox", "radio", "file"];\n'
    '  return [...form.querySelectorAll("input, textarea, [contenteditable=true]")]\n'
    "    .filter((f) => f !== e && !skip.includes(f.type) && !f.disabled && f.offsetWidth > 0)\n"
    "    .filter((f) => !empty || !full(f))\n"
    "    .map((f) => ((f.labels && f.labels[0] && f.labels[0].innerText) "
    '|| f.getAttribute("aria-label")\n'
    '      || f.placeholder || f.name || "a field without a name").trim().slice(0, 60));\n'
    "}"
)
# Said once a form is being filled in, not in the system prompt: only then is it of use (ADR-0069).
MORE_FIELDS = "The form also has: {names}. Fill in all you have text for with one browser_fill."
# Said about a list (<select>): a press opens it outside the page, where a read does not see it.
CHOOSE = 'This is a list. Choose with browser_fill, e.g. {{"fields": {{"{n}": "one of these"}}}}.'
NOT_ENTERED = (
    "Typed, but Enter was not pressed: it would send the whole form, which also has: {names}. Fill "
    "in what is still needed, then click the form's button."
)
COVERED = (
    "Error: the element did not take the action: something on the page covers it, such as an open "
    "menu, a banner or a dialog, or it is hidden. Close what covers it, or pick another element."
)


@contextlib.contextmanager
def covered(b: BrowserRunner, target: Locator, target_name: str = "") -> Iterator[None]:
    """A click or fill that waited out ``ACT_TIMEOUT_MS`` says what blocks it."""
    try:
        yield
    except PageTimeout as exc:
        raise b.blocked(target, COVERED, target_name=target_name) from exc


_FIELD_ROLES = frozenset({"textbox", "combobox", "searchbox", "spinbutton"})


def _choose_typed(
    b: BrowserRunner, page: Page, target: Locator, el: reader.Element, text: str
) -> None:
    """Text typed into a list chooses the option that reads like it. An option that pays or
    deletes is left to ``browser_fill``, which asks for it."""
    option = form.the_option(target, text)
    if option is None or page_signals.kind(option):
        raise ToolFailed(
            f"Nothing was chosen. {CHOOSE.format(n=el.n)}\n"
            f'<web_page url="{redact(page.url)}">\n{NOT_INSTRUCTIONS}\n'
            f"{shield(form.offers(target))}\n</web_page>",
            kind="NEEDS_SELECTION",
            target=el.name,
        )
    b.veil.typed(el.token, option)
    b.pressing(page)  # a list may post its form at once
    try:
        form.choose(target, option)
    except form.Stop as exc:
        raise EffectUnknown(f"Not confirmed: {exc}", kind=exc.kind, target=el.name) from exc


def _browser_commit_outcome(
    before: reader.PageView | None,
    after: reader.PageView | None,
    el: reader.Element | None,
    commit_kind: str,
) -> tuple[str, str]:
    """Classify the observed page state after a browser commit click or submit (ADR-0070)."""
    if before is None or after is None or after is before:
        return "unconfirmed", ""
    before_lines = {line.strip() for line in before.text.splitlines() if line.strip()}
    added_lines = [
        line.strip()
        for line in after.text.splitlines()
        if line.strip() and line.strip() not in before_lines
    ]
    same_n = after.element(el.n) if el is not None else None
    same_name = (
        [
            e
            for e in after.all_elements
            if e.role == el.role and e.name and e.name.casefold() == el.name.casefold()
        ]
        if el is not None and el.name
        else []
    )
    button_present = same_n is not None or bool(same_name)
    button_enabled = not same_n.off if same_n is not None else any(not e.off for e in same_name)
    button_disabled_now = button_present and not button_enabled and (el is None or not el.off)

    before_filled = [e for e in before.all_elements if e.role in _FIELD_ROLES and e.value.strip()]
    still_filled = False
    for f in before_filled:
        cur = after.element(f.n)
        if cur is not None and cur.value.strip():
            still_filled = True
            break
        if f.name and any(
            e.role in _FIELD_ROLES and e.name.casefold() == f.name.casefold() and e.value.strip()
            for e in after.all_elements
        ):
            still_filled = True
            break
    form_cleared = bool(before_filled) and not still_filled

    err = page_signals.validation_error(added_lines)
    prog = page_signals.in_progress(added_lines)
    done_text = page_signals.confirmed_done(added_lines)

    if err and button_enabled and after.url == before.url and not prog and not done_text:
        return "rejected", f'the page shows "{err}" and the submit control is still active'
    if not err:
        if after.url != before.url:
            return "confirmed", "the page navigated after the action"
        if not button_present and (form_cleared or done_text or commit_kind == "delete"):
            if form_cleared:
                return "confirmed", "the form closed or cleared after the action"
            if done_text:
                return "confirmed", f'the page shows "{done_text}"'
            return "confirmed", "the control completed and left the page"
        if button_disabled_now and form_cleared:
            return "confirmed", "the form cleared after the action"
    return "unconfirmed", ""


def _finish_browser_commit(
    out: str,
    before: reader.PageView | None,
    after: reader.PageView | None,
    el: reader.Element | None,
    commit_kind: str,
) -> str:
    verdict, detail = _browser_commit_outcome(before, after, el, commit_kind)
    if verdict == "rejected":
        raise ToolFailed(
            f"The action did not complete: {detail}. Fix the issue on the page before trying "
            f"again, or tell the user.\n{out}",
            kind="VERIFICATION_FAILED",
            target=el.name if el is not None else "",
        )
    if verdict == "confirmed":
        return ToolText(f"{out}\nConfirmed: {detail}.", confirmed=True)
    return out


def interaction_tools(b: BrowserRunner, common: dict[str, Any]) -> list[Tool]:
    def plan_click(raw: dict[str, Any]) -> dict[str, Any]:
        args = {k: v for k, v in raw.items() if not k.startswith("_")}
        el = b.element(args.get("n"))
        if b.current and el:
            if kind := b.click_kind(args) or (
                "send" if page_signals.sends(reader.as_read(el).name) else None
            ):
                args["_commit"] = kind
                args["_site"] = b.site(args)
                if el.near:  # which row's button it is, never the row's text
                    args["_item"] = hashlib.sha256(el.near.encode()).hexdigest()[:16]
            if el.role in ("tab", "treeitem", "menuitem", "option", "radio", "listitem"):
                args["_selection"] = (
                    b.current.url,
                    el.frame,
                    el.role,
                    el.name,
                    el.near,
                    el.value,
                    el.off,
                )
        return args

    def plan_enter(raw: dict[str, Any]) -> dict[str, Any]:
        args = {k: v for k, v in raw.items() if not k.startswith("_")}
        el = b.element(args.get("n"))
        if el and args.get("submit"):
            kind = b.enter_kind(args) or (
                "send" if page_signals.sends(reader.as_read(el).submit) else None
            )
            if kind:
                args.update(_commit=kind, _site=b.site(args))
        return args

    def plan_option(raw: dict[str, Any]) -> dict[str, Any]:
        args = {k: v for k, v in raw.items() if not k.startswith("_")}
        if kind := b.option_kind(args):
            args.update(_commit=kind, _site=b.site(args))
        return args

    def plan_fill(raw: dict[str, Any]) -> dict[str, Any]:
        args = {k: v for k, v in raw.items() if not k.startswith("_")}
        if kind := fill_kind(args):
            args.update(_commit=kind, _site=b.site(args))
        return args

    def fill_kind(a: dict[str, Any]) -> str | None:
        try:
            return form.choice_kind(b.current, form.wanted(a))
        except ToolFailed:  # unusable input: the call itself says so
            return None

    @b.telling_sent
    def click(a: dict[str, Any]) -> str:
        el = b.guard(a)
        b.last_unconfirmed_list = None
        before = b.current
        b.accept_next_dialog = a.get("accept_dialog") is True

        def press(page: Page) -> str | None:
            target = b.locate_target(page, a)
            if target.is_disabled():
                raise ToolFailed(
                    "Error: it is disabled, so nothing was pressed. The page wants something else "
                    "first, such as a field that is still empty.",
                    kind="VERIFICATION_FAILED",
                    target=el.name,
                )
            b.pressing(page)
            if not target.evaluate(IS_DOWNLOAD_LINK):
                with covered(b, target, el.name):
                    target.click(timeout=ACT_TIMEOUT_MS)
                return f"{CHOOSE.format(n=el.n)} {form.offers(target)}" if el.is_list else None
            download = page.expect_download(timeout=DOWNLOAD_WAIT_MS)
            with contextlib.suppress(PageTimeout), download, covered(b, target, el.name):
                target.click(timeout=ACT_TIMEOUT_MS)
            return None

        out = b.run(press)
        if el.token:
            for field_tok, offered in list(b.unconfirmed_fields.items()):
                if el.token in offered:
                    b.unconfirmed_fields.pop(field_tok, None)
        if commit := a.get("_commit"):
            return _finish_browser_commit(out, before, b.current, el, str(commit))
        return out

    @b.telling_sent
    def type_text(a: dict[str, Any]) -> str:
        el = b.guard(a)
        before = b.current
        text = str(a.get("text", ""))
        b.veil.refuse_names(text)

        def act(page: Page) -> str | None:
            target = b.locate_target(page, a)
            now = str(target.evaluate(reader.FIELD_KIND) or "")
            if now in ("password", "card", "signin"):
                raise b.left_to_user(int(a["n"]), now)
            if target.evaluate(form.IS_SELECT):
                _choose_typed(b, page, target, el, text)
                return "Chosen in the list. Enter was not pressed." if a.get("submit") else None
            input_type = el.input_type or str(
                target.evaluate("e => e.tagName === 'INPUT' ? (e.type || '').toLowerCase() : ''")
                or ""
            )
            ac = el.autocomplete.casefold()
            is_phone = input_type == "tel" or "tel" in ac.split()
            value, err = form_values.normalize_value(input_type, text, is_phone=is_phone)
            if value is None:
                raise ToolFailed(err, kind="INVALID_ARGS", target=el.name)
            is_search = bool(target.evaluate(form_lists.IS_SEARCH_FIELD))
            is_aria = bool(target.evaluate(form_lists.IS_ARIA_COMBO))
            skip_lists_for_submit = is_search and bool(a.get("submit"))
            check_lists = (
                bool(value.strip())
                and not skip_lists_for_submit
                and el.role != "spinbutton"
                and input_type not in form_lists.NO_LIST_TYPES
                and target.evaluate("e => e.tagName !== 'TEXTAREA'")
            )
            before_handle = form_lists.snapshot_lists(target) if check_lists else None
            offer_handle = None
            items: list[dict[str, Any]] = []
            listed = ""
            offered_tokens: set[str] = set()
            try:
                b.veil.typed(el.token, value)
                with covered(b, target, el.name):
                    target.fill(value, timeout=ACT_TIMEOUT_MS)
                held = str(target.evaluate(form.HELD) or "")
                if not form_values.values_match(input_type, held, value, is_phone=is_phone):
                    raise ToolFailed(
                        "The field did not keep the requested text. Nothing submitted.",
                        kind="VERIFICATION_FAILED",
                        target=el.name,
                    )
                if check_lists:
                    items, offer_handle, _, _ = form_lists.find_offers(
                        page, target, before_handle, is_aria=is_aria, wait_for_plain=True
                    )
                    if items and not is_search:
                        listed, offered_tokens = form_lists.offer_choices(
                            b, page, items, offer_handle, owner=el
                        )
            finally:
                if before_handle is not None:
                    before_handle.dispose()
                if offer_handle is not None:
                    offer_handle.dispose()

            others = target.evaluate(OTHER_FIELDS, not a.get("submit"))
            if items and not is_search:
                key = (el.token, form_values.flat(value))
                allow_repeat = bool(a.get("submit")) and not others and not a.get("_commit")
                if allow_repeat and b.last_unconfirmed_list == key:
                    b.last_unconfirmed_list = None
                    b.unconfirmed_fields.pop(el.token, None)
                    b.pressing(page)
                    target.press("Enter")
                    return None
                b.unconfirmed_fields[el.token] = offered_tokens
                b.last_unconfirmed_list = key if allow_repeat else None
                tail = ""
                if a.get("submit"):
                    tail = " Enter was not pressed."
                    if allow_repeat:
                        tail += (
                            " If you want the typed text itself, call browser_type again "
                            "with the same field, text and submit=true."
                        )
                if a.get("submit") and a.get("_commit"):
                    url = redact(page.url)
                    raise ToolFailed(
                        "A suggestion list opened and nothing is chosen yet; this field does not "
                        f'count until you click an option:\n<web_page url="{url}">\n'
                        f"{NOT_INSTRUCTIONS}\n{shield(listed)}\n</web_page>{tail}",
                        kind="NEEDS_SELECTION",
                        target=el.name,
                    )
                return (
                    "A suggestion list opened and nothing is chosen yet; this field does not "
                    f"count until you click an option:\n{listed}{tail}"
                )

            b.last_unconfirmed_list = None
            if not is_search:
                b.unconfirmed_fields.pop(el.token, None)
            if not a.get("submit"):
                if items and is_search:
                    return "Suggestions are open."
                return MORE_FIELDS.format(names=", ".join(others[:8])) if len(others) > 1 else None
            if others:  # a model sent a message with only its subject filled in (2026-12-12)
                note = NOT_ENTERED.format(names=", ".join(others[:8]))
                if a.get("_commit"):
                    raise ToolFailed(note, kind="FORM_SCOPE", target=el.name)
                return note
            b.pressing(page)
            target.press("Enter")
            return None

        out = b.run(act)
        if commit := a.get("_commit"):
            return _finish_browser_commit(out, before, b.current, el, str(commit))
        return out

    def fill(a: dict[str, Any]) -> str:
        texts = form.wanted(a)
        b.veil.refuse_names(*texts.values())
        if b.current is None:
            raise ToolFailed("Error: read the page first (browser_read).", kind="STALE_STATE")
        for label in texts:  # if any matching field is private, nothing at all is typed
            for el in form.matching_fields(b.current, label):
                if el.kind in ("password", "card", "signin", "captcha"):
                    b.guard({"n": el.n})
        return b.run(lambda page: form.fill(b, page, texts))

    @b.telling_sent
    def select(a: dict[str, Any]) -> str:
        el = b.guard(a)
        option = str(a.get("option", ""))

        def act(page: Page) -> None:
            target = b.locate_target(page, a)
            matches = target.evaluate(
                """(e, value) => Array.from(e.options || [])
                    .filter(o => o.label === value || o.value === value)
                    .map(o => ({label: o.label, value: o.value}))""",
                option,
            )
            if len(matches) != 1:
                raise ToolFailed(
                    "Choose one unambiguous option from the current list.",
                    kind="NEEDS_SELECTION",
                    target=el.name,
                )
            expected = matches[0]
            if (kind := page_signals.kind(str(expected["label"]))) and kind != b.option_kind(a):
                raise ToolFailed(  # named by its value, so nobody was asked about what it does
                    "Nothing was chosen. Name this option by the text it shows.",
                    kind="NEEDS_SELECTION",
                    target=el.name,
                )
            b.veil.typed(el.token, str(expected["label"]))
            b.pressing(page)  # a list may post its form at once
            target.select_option(**expected, timeout=ACT_TIMEOUT_MS)
            if not target.evaluate(
                """(e, wanted) => e.selectedOptions.length === 1 &&
                    e.selectedOptions[0].value === wanted.value &&
                    e.selectedOptions[0].label === wanted.label""",
                expected,
            ):
                raise EffectUnknown(
                    "Could not confirm the selection. Check the list again.",
                    kind="VERIFICATION_FAILED",
                    target=el.name,
                )

        return b.run(act)

    def upload(a: dict[str, Any]) -> str:
        b.guard(a)
        path = str(a.get("path", ""))
        if not Path(path).is_file():
            raise ToolFailed(
                f"Error: no file at {path}.",
                kind="NOT_FOUND",
                target=Path(path).name,
            )
        return b.run(lambda page: b.locate_target(page, a).set_input_files(path))

    return [
        tool(
            "browser_click",
            "Click a page element by its number.",
            object_schema(
                ["n"],
                n=number_param(),
                accept_dialog={
                    "type": "boolean",
                    "description": "Accept a confirm box the click opens.",
                },
            ),
            risk="sensitive",
            run=click,
            prepare=plan_click,
            risk_for=lambda a: "destructive" if b.click_kind(a) == "delete" else None,
            pays=lambda a: b.click_kind(a) == "payment",
            sends=b.grants,
            sends_to=b.site,
            **common,
        ),
        tool(
            "browser_type",
            "Type into one field by its number, such as a search box. For a form use browser_fill.",
            object_schema(
                ["n", "text"],
                n=number_param(),
                text=text_param("What to type."),
                submit={"type": "boolean", "description": "Press Enter after, to search."},
            ),
            risk="sensitive",
            run=type_text,
            prepare=plan_enter,
            sends=lambda a: True,
            sends_to=b.site,
            typed=lambda a: str(a.get("text", "")),
            risk_for=lambda a: "destructive" if b.enter_kind(a) == "delete" else None,
            pays=lambda a: b.enter_kind(a) == "payment",
            **common,
        ),
        tool(
            "browser_fill",
            "Fill in several fields of a page in one step. Never presses Enter or a button.",
            object_schema(
                ["fields"],
                fields={
                    "type": "object",
                    "description": (
                        "Each field's name or number, and its text. A list takes an option's "
                        'text, a tick box "yes" or "no".'
                    ),
                    "additionalProperties": {"type": "string"},
                },
            ),
            risk="sensitive",
            run=fill,
            prepare=plan_fill,
            risk_for=lambda a: "destructive" if fill_kind(a) == "delete" else None,
            pays=lambda a: fill_kind(a) == "payment",
            sends=lambda a: True,
            sends_to=b.site,
            typed=form.typed,
            **common,
        ),
        tool(
            "browser_select",
            "Pick an option of a page list by its number.",
            object_schema(
                ["n", "option"],
                n=number_param(),
                option=text_param("The option's text."),
            ),
            risk="reversible",
            run=select,
            prepare=plan_option,
            deferred=True,
            risk_for=lambda a: "destructive" if b.option_kind(a) == "delete" else None,
            pays=lambda a: b.option_kind(a) == "payment",
            **common,
        ),
        tool(
            "browser_upload",
            "Choose a file for a page's upload field by its number.",
            object_schema(
                ["n", "path"],
                n=number_param(),
                path=text_param("Absolute path of the file."),
            ),
            risk="sensitive",
            run=upload,
            deferred=True,
            sends=lambda a: True,
            uploads=lambda a: True,
            reads=lambda a: [str(a["path"])] if "path" in a else [],
            **common,
        ),
    ]
