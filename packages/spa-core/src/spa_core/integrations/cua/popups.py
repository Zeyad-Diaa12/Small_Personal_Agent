"""Reading a window that shows SPA nothing, most often because its own dialog is open (ADR-0076).

SPA then reads that dialog instead and says which window it is. A window of another program is
only named. When UI Automation cannot read the dialog either, the window manager still knows its
classic controls (ADR-0038), and keys can answer it."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations import private_windows, win32_ui
from spa_core.integrations.cua import diffing, predicates, scene
from spa_core.integrations.cua.schema import as_int
from spa_core.tools.base import ToolFailed

if TYPE_CHECKING:
    from spa_core.integrations.cua.driver import CuaDriver

Read = Callable[[dict[str, Any]], str]
SAME = "\nThis is the same as the last time you read it. Do the next step now."


@dataclass(frozen=True)
class Seen:
    raw: dict[str, Any]  # the read to go on with
    note: str = ""  # which other window it shows
    whole: bool = False  # ``note`` is all there is to say


def own(window: int, pid: int | None) -> tuple[list[win32_ui.Popup], list[win32_ui.Popup]]:
    """The windows open over ``window``: its own program's, and those of others."""
    found = win32_ui.opened_over(window)
    mine = {win32_ui.owner_of(window) or pid} | win32_ui.store_content(window)
    return [p for p in found if p.pid in mine], [p for p in found if p.pid not in mine]


def read(driver: CuaDriver, args: dict[str, Any], raw: dict[str, Any], call: Read) -> Seen:
    """What to make of ``raw``, a read of the window in ``args``. When its own dialog is read
    instead, ``args`` names that one afterwards, so everything after this is about it."""
    window = as_int(args.get("window_id"))
    if window is None or _shows(raw):
        driver.readable(window)
        return Seen(raw)
    pid = as_int(args.get("pid"))
    if not any(own(window, pid)):
        if win32_ui.web_frame(window):
            return Seen(raw)  # a page that is not awake, which the driver explains
        # Something may just be opening, or the window still building: one more look, no loop.
        if driver.settle:
            time.sleep(driver.settle * 3)
        if not any(own(window, pid)) and not _silent(raw):
            # When this look fails, the first read stands: it is no reason for a repair.
            with contextlib.suppress(Exception):
                raw = json.loads(call(args))
            if _shows(raw):
                driver.readable(window)
                return Seen(raw)
    # What the model knew of this window is not on it any more.
    driver._keep(args, raw.get("structured") or {}, str(raw.get("text") or ""))
    mine, others = own(window, pid)
    if mine or _silent(raw):
        driver.covered.add(window)
    if mine:
        seen = _instead(driver, args, mine, call)
    else:
        seen = Seen(raw, _named(others) + _nothing(driver, args, raw, window), whole=True)
        if raw.get("images") and not _silent(raw):  # the picture shows what the text could not
            seen = Seen(raw, _named(others).rstrip())
    before, driver.blank[window] = driver.blank.get(window), seen.note
    return Seen(raw, seen.note + SAME, True) if seen.whole and before == seen.note else seen


def _shows(raw: dict[str, Any]) -> bool:
    structured = raw.get("structured") or {}
    text = str(raw.get("text") or "")
    if predicates.not_answering(text, structured):
        return False
    if "elements" not in structured:
        return True  # an answer SPA does not know how to judge
    return not scene.blank(scene.read_nodes(structured, text))


def _silent(raw: dict[str, Any]) -> bool:
    return predicates.not_answering(str(raw.get("text") or ""), raw.get("structured") or {})


def _named(others: list[win32_ui.Popup]) -> str:
    said = ""
    for p in others:
        if private_windows.private_reason(p.pid or None, p.hwnd):
            said += "A window that SPA does not read or control is open over it. Tell the user.\n"
        else:
            said += (
                f"The window {grounding.quote(p.title)} (window_id {p.hwnd}) of another program is "
                "open over it. SPA did not read it; the user may have to answer it.\n"
            )
    return said


def _instead(
    driver: CuaDriver, args: dict[str, Any], mine: list[win32_ui.Popup], call: Read
) -> Seen:
    first, rest = mine[0], mine[1:]
    if reason := private_windows.private_reason(first.pid or None, first.hwnd):
        return Seen({}, f"{diffing.PRIVATE_OPENED}: {reason}. Tell the user.", whole=True)
    args["pid"], args["window_id"] = first.pid, first.hwnd
    try:
        raw = json.loads(call(args))
    except Exception:  # its program is busy with the dialog: the window manager still answers
        raw = {}
    driver.last = (first.pid, first.hwnd)
    more = "".join(
        f" Another window of it is open too: {grounding.quote(p.title)} (window_id {p.hwnd})."
        for p in rest
        if not private_windows.private_reason(p.pid or None, p.hwnd)
    )
    if raw and _shows(raw):
        return Seen(
            raw,
            f"The window you asked for shows nothing now, because its window "
            f"{grounding.quote(first.title)} (window_id {first.hwnd}) is open over it. This is "
            f"what that one shows; use window_id {first.hwnd} to answer it.{more}",
        )
    driver.views.pop((first.pid, first.hwnd), None)  # what it showed before is not known now
    return Seen(raw, diffing.describe_controls(first.hwnd, first.title) + more, whole=True)


def _nothing(driver: CuaDriver, args: dict[str, Any], raw: dict[str, Any], window: int) -> str:
    """No window of its own is open over it: what is known all the same, or what else to try."""
    if _silent(raw):
        return diffing.describe_waiting_window(args, driver._set_last)
    if win32_ui.controls(window):
        return diffing.describe_controls(window, win32_ui.title_of(window))
    if driver.vision():
        other = "Look at it with include_screenshot: true, then click a point x, y of that picture."
    else:
        other = (
            "Use a connected tool or SPA's browser if one can do this, or tell the user. Working "
            "in this window needs a model that can see screenshots (Settings > Model)."
        )
    said = "SPA can read nothing in this window, and no window of its program is open over it. "
    if said in driver.blank.get(window, "") and not raw.get("images"):
        raise ToolFailed(
            "Still nothing to read in this window. Do not read it again. " + other,
            kind="ENVIRONMENT_MISSING",
        )
    return said + other


def why_empty(driver: CuaDriver, window: int, pid: int | None) -> tuple[str, bool]:
    """Why a control cannot be found in a window whose last read showed nothing, and whether
    another window is what stands in the way. ``""`` when SPA knows no reason."""
    for p in own(window, pid)[0]:
        if not private_windows.private_reason(p.pid or None, p.hwnd):
            named = f"{grounding.quote(p.title)} (window_id {p.hwnd})"
            return f"The window {named} is open over this one. Answer it there first.", True
    if window in driver.covered:
        return (
            "This window did not show its controls when SPA last read it: another window was open "
            "or the app was busy. Read this window again with get_window_state."
        ), False
    return "", False
