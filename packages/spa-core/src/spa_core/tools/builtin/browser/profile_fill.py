"""Carrying out a plan the user said yes to: their details typed into the page, one field after
the other (ADR-0077).

Between the yes and the typing a page can change anything. So each field is read again and judged
again right before it gets something, as if there had been no plan. Another address, another page,
another version of the profile or a dialog stops everything; anything else leaves that field out.
What is said about it are names and reasons of SPA's own, never what a field holds."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from playwright.sync_api import Error, Locator, Page
from playwright.sync_api import TimeoutError as PageTimeout

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.reader import Element, StaleRead, as_read
from spa_core.shared.text import shield
from spa_core.shared.urls import exact_address, redact
from spa_core.storage.web_profile import WebProfile, WebProfileStore, values_of
from spa_core.tools.base import ErrorKind, ToolFailed
from spa_core.tools.builtin.browser import form, form_lists
from spa_core.tools.builtin.browser.profile import (
    Plan,
    Slot,
    detail_of,
    empty,
    option_for,
    same,
    same_label,
    short_label,
    usable,
)
from spa_core.tools.builtin.browser.runner import NOT_INSTRUCTIONS, BrowserRunner

SECONDS = 60  # for all fields together: well under what a browser call may take
_CLOSES_MS = 200  # a list closes when its field is left
LISTED = 20  # fields named under one heading
OPTIONS = "e => e.tagName === 'SELECT' ? [...e.options].map(o => [o.text, o.value]) : null"

_FILLED, _RIGHT, _LEFT, _CHECK = "filled", "right", "left", "check"
_HEADS = {
    _RIGHT: "Already right:",
    _CHECK: "Check these, SPA typed there but is not sure of the result:",
    _LEFT: "Left alone:",
}
_REFUSED: dict[str, tuple[str, str]] = {  # by the kind of a ``form.Stop``
    "INVALID_ARGS": (_LEFT, "it does not take this detail as the user wrote it"),
    "NEEDS_SELECTION": (_CHECK, "it wants one of its own choices"),
}
_UNSURE = (_CHECK, "the page did not keep it or marked it as wrong")


class _Halt(Exception):
    """Nothing more is typed. ``end`` is the word for the log."""

    def __init__(self, end: str, why: str, kind: ErrorKind = "STALE_STATE") -> None:
        super().__init__(why)
        self.end, self.why = end, why
        self.kind: ErrorKind = kind


class _LeaveOut(Exception):
    """This field gets nothing, and why."""


class _Covered(_LeaveOut):
    """Something lies over it now."""


def fill_plan(
    b: BrowserRunner,
    page: Page,
    plan: Plan,
    store: WebProfileStore,
    on_fill: Callable[[dict[str, Any]], object],
) -> str:
    work = _Work(b, page, plan, store)
    end = "failed"
    try:
        text = work.run()
        end = "done"
        return text
    except _Halt as exc:
        end = exc.end
        raise work.stopped(exc) from None
    finally:
        on_fill(work.entry(end))


class _Work:
    def __init__(self, b: BrowserRunner, page: Page, plan: Plan, store: WebProfileStore) -> None:
        self.b, self.page, self.plan, self.store = b, page, plan, store
        self.until = time.monotonic() + SECONDS
        self.cancels = b.session.cancels
        self.notes = len(b.notes)
        self.results: list[tuple[Slot, str, str]] = []  # field, what became of it, why
        self.right = plan.right

    # ---- the fields, one by one ------------------------------------------------------------
    def run(self) -> str:
        b, page = self.b, self.page
        before = b.views.get(id(page))  # what the model was told last
        self.still_agreed()
        checks: list[form.FieldResult] = []
        records: list[form.CheckRecord] = []
        for slot in self.plan.fill:
            self.still_agreed()
            what, why, record = self.one(slot)
            self.results.append((slot, what, why))
            checks.append(form.FieldResult(slot.label, "filled", ""))
            if record is not None:
                records.append(record)
        self.still_agreed()
        new_page, dialogs = form.leave_and_recheck(
            b, page, checks, records, self.plan.epoch, self.notes
        )
        for i, check in enumerate(checks):
            if check.status != "filled" and self.results[i][1] == _FILLED:
                self.results[i] = (self.results[i][0], *_UNSURE)
        if dialogs:
            self.still_agreed()
        if not new_page:
            self.right = self.still_right()
        if not new_page and before is not None and b.current is not None:
            # What changed is told against the page before the first field.
            b.views[id(page)] = replace(before, next_n=b.current.next_n)
        text = self.told()
        if self.plan.fill and not any(what != _LEFT for _, what, _ in self.results):
            raise ToolFailed(self.as_page(f"Error: {text}"), kind="VERIFICATION_FAILED")
        return text

    def still_agreed(self) -> WebProfile:
        """The profile, if everything the user said yes to is still so."""
        if self.b.session.cancels != self.cancels:
            raise _Halt("cancelled", "The task was cancelled.", "UNKNOWN")
        if exact_address(self.page.url) != self.plan.address:
            raise _Halt("address_changed", "The page went to another address.")
        try:
            epoch = form.page_epoch(self.page)
        except Error:
            epoch = ""
        if epoch != self.plan.epoch:
            raise _Halt("page_changed", "The page was loaded anew.")
        if len(self.b.notes) > self.notes:
            raise _Halt("dialog", "The page opened a dialog.")
        profile = self.store.get()
        if profile.revision != self.plan.revision:
            raise _Halt("profile_changed", "The user changed their profile meanwhile.")
        if time.monotonic() > self.until:
            raise _Halt("too_slow", "The page took too long.", "EXTERNAL_RATE_OR_BLOCK")
        return profile

    def one(self, slot: Slot) -> tuple[str, str, form.CheckRecord | None]:
        b, page = self.b, self.page
        try:
            try:
                el, target, value = self.ready(slot)
            except _Covered:
                if not self.results:
                    raise
                # Perhaps by a list the last field opened, which closes when that field is left.
                page.evaluate("() => document.activeElement?.blur()")
                page.wait_for_timeout(_CLOSES_MS)
                el, target, value = self.ready(slot)
        except _LeaveOut as exc:
            return _LEFT, str(exc), None
        except StaleRead:
            return _LEFT, "the page replaced it", None
        except Error:
            return _LEFT, "the page did not answer", None
        b.veil.filling(el.token, slot.detail, value, page.url)
        try:
            _, _, record = form.fill_one(
                b, page, slot.label, True, el, target, value, len(self.results)
            )
        except form.Stop as exc:
            return *_REFUSED.get(exc.kind, _UNSURE), None
        except PageTimeout:
            return _CHECK, "it did not answer in time", None
        except Error:  # a page that is gone stops everything at the next look
            return *_UNSURE, None
        if record and record.kind == "choice" and not same(slot.detail, record.expected, value):
            return _CHECK, "SPA chose the nearest entry of its list", record
        return _FILLED, "", record

    def ready(self, slot: Slot) -> tuple[Element, Locator, str]:
        """The field as it is now and what goes into it, after every check."""
        b, page = self.b, self.page
        view = form_lists.read_view(b, page)
        el = next((e for e in view.all_elements if e.token == slot.token), None)
        if el is None:
            raise _LeaveOut("it is not on the page now, or nobody can see it")
        self.same_field(slot, el, [as_read(e) for e in view.all_elements])
        target = b.locate_target(page, {"n": el.n})
        if not target.evaluate(reader.PERSON_CAN_SEE, timeout=form.CHECK_MS):
            raise _LeaveOut("nobody can see it")
        if not target.is_editable(timeout=form.CHECK_MS):
            raise _LeaveOut("it can't be changed now")
        if target.evaluate(reader.FIELD_KIND, timeout=form.CHECK_MS):
            raise _LeaveOut("only the user fills in this kind of field")
        reach = target.evaluate(reader.IN_REACH, reader.LEAST_PX, timeout=form.CHECK_MS)
        if reach == "covered":
            raise _Covered("something covers it")
        if reach:
            raise _LeaveOut("nobody can see it")
        options = target.evaluate(OPTIONS, timeout=form.CHECK_MS)
        profile = self.still_agreed()  # the last look before the detail leaves SPA
        value = (profile.answers if slot.own else values_of(profile))[slot.detail]
        if options is not None:
            chosen = option_for(slot.detail, value, [(o[0], o[1]) for o in options])
            if chosen is None:
                raise _LeaveOut("its list does not offer it")
            value = options[chosen][0]
        return el, target, value

    def same_field(self, slot: Slot, el: Element, all_now: list[Element]) -> None:
        """The field is still what the card said, judged from the page as it is now."""
        now = as_read(el)
        if not usable(now):
            raise _LeaveOut("it changed since the user agreed")
        if short_label(el) != slot.label:
            raise _LeaveOut("its label changed since the user agreed")
        if slot.own:
            wanted = same_label(slot.detail)
            twins = [e for e in all_now if usable(e) and same_label(e.name) == wanted]
            fits = same_label(now.name) == wanted and len(twins) == 1
        else:
            fits = detail_of(now) == slot.detail
        if not fits:
            raise _LeaveOut("SPA is no longer sure what it asks for")
        if now.frame_index:
            frames = self.page.frames
            live = frames[now.frame_index].url if now.frame_index < len(frames) else ""
            if not exact_address(now.frame_url) == exact_address(live) == self.plan.address:
                raise _LeaveOut("it is in a frame of another site")
        if not slot.replaces and not empty(now):
            raise _LeaveOut("it holds something now")

    def still_right(self) -> tuple[Slot, ...]:
        """What held its detail before: only what still does is called right."""
        if not self.plan.right:
            return ()
        profile = self.store.get()
        values = values_of(profile)
        view = form_lists.read_view(self.b, self.page)
        now = {e.token: as_read(e).value for e in view.all_elements}
        out = []
        for slot in self.plan.right:
            value = (profile.answers if slot.own else values).get(slot.detail, "")
            if value and same("" if slot.own else slot.detail, now.get(slot.token, ""), value):
                out.append(slot)
            else:
                self.results.append((slot, _LEFT, "it changed meanwhile"))
        return tuple(out)

    # ---- what is said ----------------------------------------------------------------------
    def told(self, not_tried: tuple[Slot, ...] = ()) -> str:
        plan = self.plan
        lines: dict[str, list[str]] = {_FILLED: [], _RIGHT: [], _CHECK: [], _LEFT: []}
        for slot, what, why in self.results:
            lines[what].append(_line(slot.n, slot.label, why or f"the user's {_name(slot)}"))
        lines[_RIGHT] += [_line(s.n, s.label, f"the user's {_name(s)}") for s in self.right]
        lines[_LEFT] += [
            *(
                _line(s.n, s.label, f"it holds something else; to replace it, name {s.detail}")
                for s in plan.other
            ),
            *(_line(s.n, s.label, f"the profile has no {_name(s)}") for s in plan.missing),
            *(_line(n, label, "it is in a frame of another site") for n, label in plan.framed),
            *(_line(n, label, "SPA is not sure what it asks for") for n, label in plan.unsure),
        ]
        count = len(lines[_FILLED])
        out = [
            f"Filled in {count} field{'' if count == 1 else 's'} from the user's profile. "
            "Nothing was pressed."
            if count
            else "Nothing was typed."
            if not lines[_CHECK]
            else "SPA typed, but no field is sure."
        ]
        out += lines[_FILLED]
        for what, head in _HEADS.items():
            if found := lines[what]:
                more = [f"- and {len(found) - LISTED} more"] if len(found) > LISTED else []
                out += [head, *found[:LISTED], *more]
        if not_tried:
            out += ["Not tried:", *(_line(s.n, s.label, _name(s)) for s in not_tried)]
        if plan.too_many:
            out.append("There are more fields. Call it again for the rest.")
        return "\n".join(out)

    def stopped(self, halt: _Halt) -> ToolFailed:
        text = self.told(self.plan.fill[len(self.results) :])
        notes = self.b.notes[self.notes :]
        del self.b.notes[self.notes :]
        return ToolFailed(
            f"Error: {halt.why} SPA stopped.\n" + self.as_page("\n".join([text, *notes])),
            kind=halt.kind,
        )

    def as_page(self, text: str) -> str:
        """Labels are the page's words."""
        url = redact(self.page.url)
        return f'<web_page url="{url}">\n{NOT_INSTRUCTIONS}\n{shield(text)}\n</web_page>'

    def entry(self, end: str) -> dict[str, Any]:
        """For the log: names and counts, never a value or a label of the page."""
        by = [what for _, what, _ in self.results]
        used = {
            "own answer" if slot.own else slot.detail
            for slot, what, _ in self.results
            if what in (_FILLED, _CHECK)
        }
        return {
            "address": self.plan.address,
            "details": sorted(used),
            "filled": by.count(_FILLED),
            "unsure": by.count(_CHECK),
            "left": by.count(_LEFT),
            "already_right": len(self.right),
            "end": end,
        }


def _name(slot: Slot) -> str:
    return f'"{slot.detail}"' if slot.own else slot.detail.replace("_", " ")


def _line(n: int, label: str, why: str) -> str:
    return f'- [{n}] "{label}": {why}'
