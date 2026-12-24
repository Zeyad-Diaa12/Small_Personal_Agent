"""Keys into a window that takes them but has no text field, such as one that shows its value as
plain text (ADR-0076, point 8).

Keys go to whatever has the keyboard, so SPA sends them only when it can tell that this is the
window the call names. It asks when the call is planned, so no card is shown for nothing, and
again right before the keys. It never brings the window to the front for this."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from spa_core.config.settings import app_key
from spa_core.integrations import code_hosts, local_apps, private_windows, win32_ui, win32_uia
from spa_core.integrations import cua_grounding as grounding
from spa_core.integrations.cua import diffing, popups, predicates, scene
from spa_core.integrations.cua.constants import NO_ROUTE, UNREAD, WEB_HOSTS
from spa_core.integrations.cua.schema import as_int, clip
from spa_core.shared.urls import redact_text
from spa_core.tools.base import ErrorKind, ToolFailed, ToolText

if TYPE_CHECKING:
    from spa_core.integrations.cua.driver import CuaDriver

NOTE = " (the window itself, which has no text field)"
CONSOLES = ("CONSOLEWINDOWCLASS", "PSEUDOCONSOLEWINDOW", "CASCADIA_HOSTING_WINDOW_CLASS")
BROWSERS = ("MOZILLAWINDOWCLASS",)  # a page without any of the parts WEB_HOSTS names
# What Space or Enter presses when it has the keyboard.
PRESSABLE = frozenset({
    "Button", "CheckBox", "Hyperlink", "ListItem", "RadioButton", "SplitButton", "TabItem",
    "TreeItem", "DataItem", "Image",
})  # fmt: skip
MENUS = ("Menu", "MenuItem")


def _no(why: str, kind: ErrorKind = "INVALID_ARGS") -> ToolFailed:
    return ToolFailed(
        f"This window has no text field to use, so the text would go nowhere. {why}", kind=kind
    )


def unnamed(args: dict[str, Any]) -> ToolFailed:
    return _no(
        "Its keys can go to the window itself if you name it: make the same call with "
        f"window_id {as_int(args.get('window_id'))}."
    )


def refusal(window: int, pid: int, view: grounding.View, text: str) -> ToolFailed | None:
    """Why the keys must not be sent to this window now, or None when they may be."""
    return _lasting(window, pid, view, text) or _now(window, pid, text)


def _lasting(window: int, pid: int, view: grounding.View, text: str) -> ToolFailed | None:
    """What does not change from one moment to the next."""
    if reason := private_windows.private_reason(pid or None, window):
        return ToolFailed(
            f"SPA does not read or control this: {reason}.", kind="PERMISSION_OR_LOCKED"
        )
    if view.has_password:
        return _no("It asks for a sign-in, which the user does.", "PERMISSION_OR_LOCKED")
    web = win32_ui.web_frame(window) or win32_ui.has_class(window, *WEB_HOSTS)
    web = web or win32_ui.class_of(window) in BROWSERS or any(n.web for n in view.nodes)
    if web or view.frame_only:
        return _no(
            "In a web page or a web-based app text goes only into a field: use fill with the "
            "field's name, or click the place first."
        )
    exes = [private_windows.process_exe(p) or "" for p in _programs(window, pid)]
    terminal = win32_ui.class_of(window) in CONSOLES or any(
        code_hosts.is_code_host(exe) for exe in exes if exe
    )
    if terminal:
        return _no("It belongs to a program that runs what is typed.", "PERMISSION_OR_LOCKED")
    if view.partial or scene.blank(view.nodes):
        return _no(
            "SPA could not read all of it, so it cannot tell whether a field is there. Read it "
            "again, or press its buttons with click.",
            "STALE_STATE",
        )
    if held := [n for n in view.nodes if n.field]:
        return _no(f"It has fields that cannot be typed into now: {grounding.listed(held)}.")
    if any(ord(c) < 32 and c not in "\r\n" for c in text):
        return _no("Send Tab and other special keys with press_key.")
    return None


def _now(window: int, pid: int, text: str) -> ToolFailed | None:
    """What can change at any moment. The slow question comes first, so the quick ones about the
    window in front are answered right before the keys."""
    held = win32_uia.holder()
    if win32_ui.in_front() != window:
        return _no(
            "Its keys can go to the window itself only while it is in front. Bring it there with "
            "computer__bring_to_front (find_tools loads it), then make this call again; or press "
            "its buttons with click.",
            "STALE_STATE",
        )
    if over := win32_ui.opened_over(window):
        if private_windows.private_reason(over[0].pid or None, over[0].hwnd):
            return _no("Another window is open over it. Tell the user.", "COVERED")
        named = f"{grounding.quote(over[0].title)} (window_id {over[0].hwnd})"
        return _no(f"The window {named} is open over it: answer that one first.", "COVERED")
    if win32_ui.is_disabled(window):
        return _no("It takes no input now.", "STALE_STATE")
    if win32_ui.in_menu(window) or (held and held.role in MENUS):
        return _no(
            "A menu is open. Choose from it with click, or close it with press_key escape.",
            "COVERED",
        )
    programs, keyboard = _programs(window, pid), win32_ui.keyboard_in()
    if keyboard is not None and (keyboard[0] != window or keyboard[1] not in programs):
        held = None
    if held is None or held.pid not in programs:
        return _no(
            "SPA cannot confirm that the keyboard is in this window and in no other program. "
            "Press its buttons with click instead.",
            "STALE_STATE",
        )
    if held.password:
        return _no("The cursor is in a password field, for the user.", "PERMISSION_OR_LOCKED")
    if held.role in PRESSABLE and any(c in text for c in " \r\n"):
        return _no(
            f"{held.role} {grounding.quote(held.name)} has the keyboard, and a space or a line "
            "break would press it. Send the text without them, and press what you mean with click."
        )
    return None


def _programs(window: int, pid: int) -> set[int]:
    """The processes that are this window's program. Windows frames every Store app with one
    process of its own; the app itself is the content of that frame."""
    owner = win32_ui.owner_of(window) or 0
    if not owner:
        return set()
    programs = {owner}
    if app_key(private_windows.process_exe(owner) or "") == local_apps.STORE_HOST:
        programs |= win32_ui.store_content(window)
    return programs if not pid or pid in programs else set()


def send(
    driver: CuaDriver,
    args: dict[str, Any],
    inner: Callable[[dict[str, Any]], str],
    props: set[str],
) -> ToolText:
    """Check once more on a fresh read, send the keys once, and say what they changed."""
    window, pid = as_int(args.get("window_id")) or 0, as_int(args.get("pid")) or 0
    text = str(args.get("text") or "")
    view = _fresh(driver, args)
    if view is None:
        raise _no("SPA could not read it right before typing. Read it again.", "STALE_STATE")
    title = win32_ui.title_of(window)
    call = {k: v for k, v in args.items() if k != "delivery_mode"}
    if "delivery_mode" in props and driver._may_front():
        # Real keys: posted ones do not reach every such window. It is in front already.
        call["delivery_mode"] = "foreground"
    if why := refusal(window, pid, view, text):
        raise why
    pressed = "pressed" if any(c in text for c in "\r\n") else ""
    try:
        inner(call)
    except Exception as exc:
        said = str(exc).lower()
        if "timed out" in said:
            hung = driver._hung("type_text", args, (None, ""))
            return ToolText(clip(redact_text(hung)), sent=pressed, window=window, entered=True)
        if any(route in said for route in NO_ROUTE) and not driver._may_front():
            raise ToolFailed(
                "This app takes only real keys, and those are off in Settings > Computer use. "
                "Tell the user.",
                kind="PERMISSION_OR_LOCKED",
            ) from exc
        if isinstance(exc, ToolFailed) and not predicates.focus_denied(str(exc)):
            exc.window, exc.entered = window, True  # part of it may be in
        raise
    driver._cursor.pop((pid, window), None)
    driver._flipped.pop((pid, window), None)
    said, changed = _outcome(driver, args, window, pid, title)
    name = grounding.quote(title) if title else "the window"
    if not changed:
        failed = ToolFailed(
            f"The keys were sent to {name}, but {said} SPA cannot tell whether they arrived. Do "
            "not send them again before you have checked the window"
            + (" with include_screenshot: true." if driver.vision() else "."),
            kind="VERIFICATION_FAILED",
        )
        failed.window, failed.entered = window, True
        raise failed
    head = f"Typed into the window {name} itself, which has no text field."
    out = clip(redact_text(f"{head}\n{said}"))
    return ToolText(out, sent=pressed, window=window, entered=True)


def _fresh(driver: CuaDriver, args: dict[str, Any]) -> grounding.View | None:
    if driver._read is None:
        return None
    try:
        raw = json.loads(driver._read(driver._reading(args)))
    except Exception:
        return None
    return driver._keep(args, raw.get("structured") or {}, str(raw.get("text") or ""))


def _outcome(
    driver: CuaDriver, args: dict[str, Any], window: int, pid: int, title: str
) -> tuple[str, bool]:
    """What the keys did, and whether SPA saw anything of it. Some effects show late: one more
    look, not a loop."""
    said, seen = "", False
    for wait in (driver.settle, driver.settle * 3):
        said, seen = _look(driver, args, window, pid, title, wait)
        if seen:
            break
    if win32_ui.in_front() != window and not win32_ui.opened_over(window):
        said += " Another window came to the front meanwhile, so some keys may have gone there."
    return said.strip(), seen


def _look(
    driver: CuaDriver, args: dict[str, Any], window: int, pid: int, title: str, wait: float
) -> tuple[str, bool]:
    lines: list[str] = []
    if wait:
        time.sleep(wait)
    if not win32_ui.exists(window):
        return "The window closed.", True
    mine, others = popups.own(window, pid)
    for popup in [*mine, *others][:1]:
        if private_windows.private_reason(popup.pid or None, popup.hwnd):
            lines.append(f"{diffing.PRIVATE_OPENED}. Tell the user.")
        else:
            lines.append(
                f"The window {grounding.quote(popup.title)} (window_id {popup.hwnd}) opened over "
                "it, so part of the text may have gone there. Read it before you go on."
            )
            if mine:
                driver._set_last((popup.pid, popup.hwnd))
    now = win32_ui.title_of(window)
    if now != title:
        lines.append(f"Its title is now {grounding.quote(now)}.")
    if lines:
        return "\n".join(lines), True
    change = driver._changed(args, 0)
    if change == UNREAD:
        return "SPA could not read the window afterwards.", False
    if change.startswith(grounding.NO_CHANGE):
        return "SPA sees no change in it.", False
    return change, True
