"""What an action did, in words: windows that opened, hangs and the dialog that closed
(ADR-0035, ADR-0038, ADR-0069)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations import private_windows, win32_ui
from spa_core.integrations.cua import scene
from spa_core.integrations.cua.constants import (
    CALL_SECONDS,
    COORDS,
    VERBS,
)
from spa_core.integrations.cua.schema import as_int
from spa_core.shared import page_signals

PRIVATE_OPENED = "A window opened that SPA does not read or control"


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
    if reason := private_windows.private_reason(pid, hwnd):
        return f"{PRIVATE_OPENED}: {reason}. Tell the user."
    return (
        f"It opened the window '{title}' (window_id {hwnd}), which waits for an answer. "
        "Read it with get_window_state and answer it there."
    )


def describe_waiting_window(
    args: dict[str, Any], set_last: Callable[[tuple[int, int]], None]
) -> str:
    """Describe the app window that waits for an answer when accessibility is blocked: one open
    over the target, or the target itself when it is the dialog."""
    pid, window = as_int(args.get("pid")), as_int(args.get("window_id"))
    if pid is None:
        return "Find its window with list_windows."
    waiting = _waits(pid, window)
    if waiting is None:
        return "Its window does not answer right now. Wait a moment, then read it again."
    hwnd, title = waiting
    set_last((pid, hwnd))
    if reason := private_windows.private_reason(pid, hwnd):
        return f"{PRIVATE_OPENED}: {reason}. Tell the user."
    return describe_controls(hwnd, title)


def _waits(pid: int, window: int | None) -> tuple[int, str] | None:
    for popup in win32_ui.opened_over(window) if window is not None else ():
        if popup.pid == pid:
            return popup.hwnd, popup.title
    # A dialog that names no owner is still in front of the window it blocks. A window that
    # takes no input waits for nothing, least of all the one a dialog belongs to.
    listed = [] if window and win32_ui.store_content(window) else win32_ui.windows_of(pid)
    for hwnd, title in listed:
        if hwnd == window:
            break
        if not win32_ui.is_disabled(hwnd):
            return hwnd, title
    if window is not None and not win32_ui.is_disabled(window) and win32_ui.controls(window):
        return window, win32_ui.title_of(window)
    return None


def describe_controls(hwnd: int, title: str) -> str:
    """A window through its classic controls, with how to answer it."""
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


def after_keys(hwnd: int) -> str:
    """What the window manager knows of a window UI Automation could not read after keys."""
    if not win32_ui.exists(hwnd):
        return "\nThe window closed."
    shown = "\n".join(f"- {c.describe()}" for c in win32_ui.controls(hwnd))
    return f"\nWindows says it shows this now:\n{shown}" if shown else ""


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


CHOICE_ROLES = ("RadioButton", "ListItem", "MenuItem", "Option")


def choices_opened(before: grounding.View, now: grounding.View, button: grounding.Row) -> str:
    """Keep a menu's own choices separate from same-named controls elsewhere."""
    known = {(r.role, r.name) for r in before.rows.values()}
    options = [
        r
        for r in scene.active(now.nodes)
        if r.role in CHOICE_ROLES
        and r.ref >= 0
        and not r.password
        and (r.role, r.name) not in known
    ]
    # Ordinary command menus and navigation lists are not value pickers.
    # Extend the scope only with evidence of a selection owned by this opener.
    if not any(r.selected and r.name and r.name in button.name for r in options):
        options = [r for r in options if r.role == "RadioButton"]
    if not options:
        return ""
    now.choice_opener = button
    now.choice_refs = frozenset(r.ref for r in options)
    return choice_hint(now)


def choice_hint(view: grounding.View) -> str:
    opener = view.choice_opener
    if not opener:
        return ""
    choices = "; ".join(scene.describe(r) for r in view.choices()[:12])
    return (
        f"Choices opened by {opener.describe()}. Click the matching option by "
        f"element_index only. Do not type or click a navigation item.\n{choices}\n"
    )


def confirmed_choice(before: grounding.View, now: grounding.View, choice: grounding.Row) -> bool:
    """A disappearing popup or changes to nearby controls do not confirm the choice."""
    opener = before.choice_opener
    if not opener or now is before or not choice.name:
        return False
    # A value-bearing opener often changes its accessible name and therefore its number.
    previous = [r for r in before.choices() if r.selected and r.name and r.name in opener.name]
    if len(previous) == 1:
        expected = opener.name.replace(previous[0].name, choice.name, 1)
        matches = [r for r in now.rows.values() if r.role == opener.role and r.name == expected]
        return len(matches) == 1 and (
            expected == opener.name
            or not any(r.role == opener.role and r.name == opener.name for r in now.rows.values())
        )
    current = now.numbered(choice.ref)
    return bool(current and current.selected and current.name == choice.name)


def what_changed(
    before: list[grounding.Row], view: grounding.View, behind: list[grounding.Row] | None
) -> str:
    """The window after an action against the window before it. When a dialog closed, what
    matters is the window behind it: a picker that adds nothing used to read as a success."""
    was, now = scene.dialog_at(before), scene.dialog_at(view.nodes)
    if was is not None and now is None:
        lines = scene.changes(behind, view.nodes) if behind else []
        named = f" {grounding.quote(before[was].name, 80)}" if before[was].name else ""
        head = f"The dialog{named} closed"
        if behind and not lines:
            return f"{head}, and nothing else in the window changed: it added or set nothing."
        return f"{head}.\n" + (grounding.report(lines) if lines else "Read the window again.")
    text = grounding.report(scene.changes(before, view.nodes))
    if now is not None:
        return f"{scene.dialog_note(view.nodes)}\n{text}"
    if (
        len(view.rows) > 24
        and scene.form_summary(before) != (summary := scene.form_summary(view.nodes))
        and summary
    ):
        return f"{summary}\n{text}"
    return text


_TEXT_ROLES = frozenset({"Text", "Alert", "StatusBar"})


def commit_outcome(
    before: grounding.View,
    now: grounding.View | None,
    button: grounding.Row,
    commit_kind: str,
) -> tuple[str, str]:
    """Classify the observed window state after pressing a commit button (ADR-0070).

    Returns ``(verdict, detail)`` where ``verdict`` is ``"confirmed"``, ``"in_progress"``,
    ``"rejected"``, or ``"unconfirmed"``. Driven by structural UI transitions (window/dialog
    closure, button disappearance/disabling, filled fields clearing) combined with general
    validation/progress/confirmation text signals.
    """
    if now is None:
        return "confirmed", "the window closed after the action"
    if now is before:
        return "unconfirmed", ""

    before_nodes = scene.active(before.nodes)
    now_nodes = scene.active(now.nodes)

    before_texts = {(n.role, n.name) for n in before.nodes if n.name}
    added_texts = [
        n.name
        for n in now_nodes
        if n.name and n.role in _TEXT_ROLES and (n.role, n.name) not in before_texts
    ]

    same_ref = now.numbered(button.ref) if button.ref >= 0 else None
    same_name = (
        [
            n
            for n in now_nodes
            if n.role == button.role and n.name and n.name.casefold() == button.name.casefold()
        ]
        if button.name
        else []
    )
    button_present = (same_ref is not None and same_ref in now_nodes) or bool(same_name)
    button_enabled = (
        same_ref.enabled
        if (same_ref is not None and same_ref in now_nodes)
        else any(n.enabled for n in same_name)
    )
    button_disabled_now = button_present and not button_enabled and button.enabled

    dialog_closed = scene.dialog_at(before.nodes) is not None and scene.dialog_at(now.nodes) is None
    before_filled = [n for n in before_nodes if n.field and n.value]
    still_filled = False
    for f in before_filled:
        cur = now.numbered(f.ref) if f.ref >= 0 else None
        if cur is not None and cur in now_nodes and cur.value:
            still_filled = True
            break
        if f.name and any(
            n.field and n.name.casefold() == f.name.casefold() and n.value for n in now_nodes
        ):
            still_filled = True
            break
    form_cleared = bool(before_filled) and not still_filled

    err = page_signals.validation_error(added_texts)
    prog = page_signals.in_progress(added_texts)
    done_text = page_signals.confirmed_done(added_texts)

    if err and button_enabled and not prog and not done_text:
        return "rejected", f'the window shows "{err}" and {button.describe()} is still active'

    if not err:
        if dialog_closed:
            return "confirmed", "the dialog closed after the action"
        if not button_present and (form_cleared or done_text or commit_kind == "delete"):
            if form_cleared:
                return "confirmed", f"the form closed after pressing {button.describe()}"
            if done_text:
                return "confirmed", f'the window shows "{done_text}"'
            return "confirmed", f"{button.describe()} completed and left the window"
        if button_disabled_now and form_cleared:
            return "confirmed", f"the form cleared after pressing {button.describe()}"

    if button_disabled_now or (prog and not err and not form_cleared and not dialog_closed):
        return "in_progress", prog or f"{button.describe()} is disabled while processing"

    return "unconfirmed", ""
