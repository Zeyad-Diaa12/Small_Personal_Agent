"""Post-action window diffing and blocking-dialog reporting for cua-driver (ADR-0035, ADR-0038)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations import private_windows, win32_ui
from spa_core.integrations.cua.constants import (
    CALL_SECONDS,
    COORDS,
    MAX_DEPTH,
    MAX_ELEMENTS,
    RENUMBERED,
    VERBS,
)
from spa_core.integrations.cua.schema import as_int
from spa_core.shared.urls import redact_text


def compare_views(view: grounding.View, tree: str) -> str:
    """Compare a full fallback window read against the previous view."""
    tree = redact_text(tree)
    new_rows, new_texts = grounding.parse_tree(tree), grounding.texts(tree)
    if view.rows and not new_rows:
        view.rows, view.texts = {}, ()
        return "SPA could not read the window after this action; read it to check."
    lines = grounding.compare(view.rows, new_rows, view.texts, new_texts)
    view.rows, view.texts = new_rows, new_texts
    if not lines:
        return "The window changed a lot; read it again to see it."
    return grounding.report(lines) + RENUMBERED


def describe_opened_dialog(
    args: dict[str, Any], set_last: Callable[[tuple[int, int]], None]
) -> str:
    """Describe a newly opened modal dialog waiting over the target window, or ``""``."""
    pid, window = as_int(args.get("pid")), as_int(args.get("window_id"))
    waiting = win32_ui.waiting_over(window) if window is not None else None
    if pid is None or waiting is None:
        return ""
    hwnd, title = waiting
    set_last((pid, hwnd))
    if private_windows.private_reason(pid, hwnd):
        return "A private window opened (a sign-in or password prompt). Tell the user."
    return (
        f"It opened the window '{title}' (window_id {hwnd}), which waits for an answer. "
        "Read it with get_window_state and answer it there."
    )


def describe_waiting_window(
    args: dict[str, Any], set_last: Callable[[tuple[int, int]], None]
) -> str:
    """Describe an app window waiting for keyboard input when accessibility is blocked."""
    pid, window = as_int(args.get("pid")), as_int(args.get("window_id"))
    if pid is None:
        return "Find its window with list_windows."
    others = [(h, t) for h, t in win32_ui.windows_of(pid) if h != window]
    if not others:
        return "Its window does not answer right now. Wait a moment, then read it again."
    hwnd, title = others[0]
    set_last((pid, hwnd))
    if private_windows.private_reason(pid, hwnd):
        return "A private window opened (a sign-in or password prompt). Tell the user."
    shown = [f"- {c.describe()}" for c in win32_ui.controls(hwnd)]
    head = (
        f"The window '{title}' (window_id {hwnd}) is open and waiting. Its controls cannot "
        "be read one by one while it waits"
    )
    body = (":\n" + "\n".join(shown)) if shown else ", and it shows no controls SPA can name."
    return (
        head + body + "\nAnswer it with keys, in this window: type_text types into the field "
        "that has the focus, press_key with key tab moves to the next control, return "
        "presses the default button, escape cancels. Then read the main window again."
    )


def format_action_head(
    remote: str,
    args: dict[str, Any],
    hit: tuple[grounding.Row | None, str],
    out: str,
    how: str = "",
) -> str:
    row, note = hit
    if row is not None:
        what = row.describe()
    elif any(k in args for k in COORDS):
        what = "a point of the window's screenshot"
    else:
        what = "the window"
    head = f"{VERBS.get(remote, 'Acted in')} {what}{how}.{note}"
    first = out.strip().splitlines()[0] if out.strip() else ""
    if first and not first.startswith("Sent") and "Performed" not in first:
        head += f" Driver: {first[:200]}"
    return head


def format_hang_report(
    remote: str,
    hit: tuple[grounding.Row | None, str],
    waiting_text: str,
    *,
    restarted: bool,
) -> str:
    row = hit[0]
    what = row.describe() if row is not None else "the window"
    verb = "Read" if remote == "get_window_state" else VERBS.get(remote, "Acted in")
    text = (
        f"{verb} {what}, but the app did not answer for {int(CALL_SECONDS)} seconds. It is "
        "most likely showing a window that waits for an answer.\n" + waiting_text
    )
    if not restarted:
        text += "\nComputer use could not start again; tell the user."
    return text


def diff_window_changes(
    args: dict[str, Any],
    *,
    views: dict[tuple[int, int], grounding.View],
    snapshots: dict[tuple[int, int], str],
    read_fn: Callable[[dict[str, Any]], str] | None,
    settle: float,
) -> str:
    """Read the window again as a diff against its previous view and update cached rows."""
    key = (as_int(args.get("pid")), as_int(args.get("window_id")))
    view = views.get(key)  # type: ignore[arg-type]
    if read_fn is None or view is None or None in key:
        return "Read the window to see what changed."
    if settle:
        time.sleep(settle)
    query = {"query": view.query} if view.query else {}
    read = {
        "pid": key[0],
        "window_id": key[1],
        "since": view.snapshot,
        "include_screenshot": False,
        "include_accessibility_tree": True,
        "max_elements": view.max_elements or MAX_ELEMENTS,
        "max_depth": MAX_DEPTH,
        **query,
    }

    def reread(req: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        raw = json.loads(read_fn(req))
        structured = raw.get("structured") or {}
        snap = structured.get("snapshot_id")
        if not isinstance(snap, str):
            return None, ""
        snapshots.pop(key, None)  # type: ignore[arg-type]
        snapshots[key] = snap  # type: ignore[index]
        view.snapshot = snap
        return structured, redact_text(str(raw.get("text") or ""))

    try:
        structured, text = reread(read)
        if structured is None:
            return "Read the window to see what changed."
        status = structured.get("since_status")
        if status == "no_change":
            return grounding.report([])
        if status != "diff":
            return compare_views(view, text)
        lines = grounding.diff_lines(text)
        if "reindexed" in text:
            full_req = {k: v for k, v in read.items() if k != "since"}
            structured, full = reread(full_req)
            view.rows = grounding.parse_tree(full) if structured is not None else {}
            view.texts = grounding.texts(full) if structured is not None else view.texts
            return grounding.report(lines) + RENUMBERED
    except Exception:
        return "SPA could not read the window after this action; read it to check."
    view.rows = grounding.apply_diff(view.rows, lines)
    view.texts += tuple(grounding.texts("\n".join(f"- {x[2:]}" for x in lines)))
    return grounding.report(lines)
