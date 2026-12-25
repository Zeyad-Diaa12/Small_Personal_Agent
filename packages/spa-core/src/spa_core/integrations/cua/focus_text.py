"""Text for whatever field of a window has the keyboard, when the call names no field: often a
dialog UI Automation cannot read while it waits (ADR-0038, ADR-0076).

The window manager says which classic field that is and what it holds, so SPA sees to it that the
text reaches one, and says so when it did not."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from spa_core.integrations import win32_ui
from spa_core.integrations.cua import diffing
from spa_core.tools.base import ToolFailed

if TYPE_CHECKING:
    from spa_core.integrations.cua.driver import CuaDriver

Held = tuple[list[str], ...]  # what the fields held, at each moment before the text was sent


def make_way(driver: CuaDriver, args: dict[str, Any], window: int, props: set[str]) -> Held:
    """See that a field will get the text, and take away the selected text it replaces."""
    if win32_ui.keyboard_elsewhere(window) and args.get("delivery_mode") != "foreground":
        # A dialog had opened, but its main window kept the keyboard: the text went nowhere, and
        # Enter then saved under the old name (2026-12-25).
        if "delivery_mode" not in props or not driver.foreground():
            raise ToolFailed(
                "Nothing was typed: another window of this app has the keyboard, and bringing "
                "windows to the front is off in Settings > Computer use. Tell the user.",
                kind="PERMISSION_OR_LOCKED",
            )
        args["delivery_mode"] = "foreground"
    before = _fields(window)
    # cua-driver 0.71.1 takes the end of the text for what was there before when the selected
    # text it types over ended the same way, and types that end once more: a name over a selected
    # "Untitled.txt" became "plan.txt.txt" (2026-12-25).
    return (before, _fields(window)) if win32_ui.drop_selected(window) else (before,)


def check(driver: CuaDriver, window: int, text: str, held: Held) -> None:
    """Text that reached no field is an error: the next Enter would confirm what was there."""
    want = " ".join(text.split())[: win32_ui.MAX_TEXT]
    for wait in (0.0, driver.settle * 3):
        if wait:
            time.sleep(wait)
        now = _fields(window)
        if not now or now not in held or any(want in value for value in now):
            return
        if any(len(value) >= win32_ui.MAX_TEXT for value in now):
            return  # only the start of a long text is known, so it can change unseen
    raise ToolFailed(
        "The text did not go in: no field of the window changed. Do not press Enter yet."
        f"{diffing.after_keys(window)}",
        kind="VERIFICATION_FAILED",
    )


def _fields(window: int) -> list[str]:
    """What the fields of a window hold; nothing for one with a password field, which never
    shows its text."""
    fields = [c for c in win32_ui.controls(window) if c.kind == "Field"]
    return [] if any(c.password for c in fields) else [c.text for c in fields]
