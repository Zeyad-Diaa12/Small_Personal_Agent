"""Page interaction tools for SPA's browser (click, type, select, upload)."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from playwright.sync_api import Error, Locator, Page
from playwright.sync_api import TimeoutError as PageTimeout

from spa_core.integrations.browser import reader
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool
from spa_core.tools.builtin.browser.runner import (
    DOWNLOAD_WAIT_MS,
    IS_DOWNLOAD_LINK,
    BrowserRunner,
    number_param,
)

# A click or a fill that cannot happen in this time is blocked by something on the page; a
# 20-second wait per try was what a small model got before (v0.2.0 run, 2026-12-07).
ACT_TIMEOUT_MS = 5_000
COVERED = (
    "Error: the element did not take the action: something on the page covers it, such as an open "
    "menu, a banner or a dialog, or it is hidden. Close what covers it, or pick another element."
)


@contextlib.contextmanager
def covered(b: BrowserRunner, target: Locator) -> Iterator[None]:
    """A click or fill that waited out ``ACT_TIMEOUT_MS`` says what blocks it."""
    try:
        yield
    except PageTimeout as exc:
        raise b.blocked(target, COVERED) from exc


def interaction_tools(b: BrowserRunner, common: dict[str, Any]) -> list[Tool]:
    def click(a: dict[str, Any]) -> str:
        b.guard(a)
        b.accept_next_dialog = a.get("accept_dialog") is True

        def press(page: Page) -> None:
            target = b.locate_target(page, a)
            if not target.evaluate(IS_DOWNLOAD_LINK):
                with covered(b, target):
                    target.click(timeout=ACT_TIMEOUT_MS)
                return
            download = page.expect_download(timeout=DOWNLOAD_WAIT_MS)
            with contextlib.suppress(PageTimeout), download, covered(b, target):
                target.click(timeout=ACT_TIMEOUT_MS)

        return b.run(press)

    def type_text(a: dict[str, Any]) -> str:
        b.guard(a)
        text = str(a.get("text", ""))

        def act(page: Page) -> None:
            target = b.locate_target(page, a)
            now = str(target.evaluate(reader.FIELD_KIND) or "")
            if now in ("password", "card", "signin"):
                raise b.left_to_user(int(a["n"]), now)
            with covered(b, target):
                target.fill(text, timeout=ACT_TIMEOUT_MS)
            if a.get("submit"):
                target.press("Enter")

        return b.run(act)

    def select(a: dict[str, Any]) -> str:
        b.guard(a)
        option = str(a.get("option", ""))

        def act(page: Page) -> None:
            target = b.locate_target(page, a)
            try:
                target.select_option(label=option)
            except Error:
                target.select_option(value=option)

        return b.run(act)

    def upload(a: dict[str, Any]) -> str:
        b.guard(a)
        path = str(a.get("path", ""))
        if not Path(path).is_file():
            raise ToolFailed(f"Error: no file at {path}.")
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
            risk_for=lambda a: "destructive" if b.click_kind(a) == "delete" else None,
            pays=lambda a: b.click_kind(a) == "payment",
            sends=b.grants,
            sends_to=b.site,
            **common,
        ),
        tool(
            "browser_type",
            "Type text into a page field by its number.",
            object_schema(
                ["n", "text"],
                n=number_param(),
                text=text_param("What to type."),
                submit={"type": "boolean", "description": "Press Enter after."},
            ),
            risk="sensitive",
            run=type_text,
            sends=lambda a: True,
            sends_to=b.site,
            typed=lambda a: str(a.get("text", "")),
            risk_for=lambda a: "destructive" if b.enter_kind(a) == "delete" else None,
            pays=lambda a: b.enter_kind(a) == "payment",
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
