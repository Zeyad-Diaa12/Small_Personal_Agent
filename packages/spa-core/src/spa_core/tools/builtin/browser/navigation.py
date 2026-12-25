"""Navigation and reading tools for SPA's browser (open, read, scroll, back, tabs, wait)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import unquote_plus, urljoin, urlparse

from playwright.sync_api import BrowserContext, Error, Page

from spa_core.integrations.browser import reader
from spa_core.integrations.browser.session import BrowserUnavailable
from spa_core.integrations.browser.veil import LIVE
from spa_core.shared.text import clip_strings, shield
from spa_core.shared.urls import host_of, redact
from spa_core.tools.base import Tool, ToolFailed, object_schema, text_param, tool
from spa_core.tools.builtin.apps import own_browser_steer
from spa_core.tools.builtin.browser.runner import (
    MAX_WAIT_S,
    NOT_INSTRUCTIONS,
    BrowserRunner,
    number_param,
    url_domain,
)
from spa_core.tools.builtin.browser.vision import visual_read

MATCHED_CHARS = 2000  # of the text a search found, before the page itself


def _wait_for_shown(b: BrowserRunner, page: Page, text: str) -> None:
    """Wait for ``text`` as the model would read it, so waiting is no way to try out a guess."""
    wanted = " ".join(text.split()).casefold()
    end = time.monotonic() + MAX_WAIT_S
    while True:
        try:
            said = b.veil.hide(str(page.evaluate(LIVE)["text"]), page.url)
        except Error:  # the page is loading anew
            if page.is_closed():
                raise
            said = ""
        if wanted in " ".join(said.split()).casefold():
            return
        if time.monotonic() >= end:
            raise ToolFailed(
                "Error: timed out waiting for that text.", kind="EXTERNAL_RATE_OR_BLOCK"
            )
        page.wait_for_timeout(200)


def navigation_tools(
    b: BrowserRunner, common: dict[str, Any], spa_browser: Callable[[], str | None] = lambda: None
) -> list[Tool]:
    """``spa_browser`` gives the id of SPA's browser."""

    def _url(a: dict[str, Any]) -> str:
        url = str(a.get("url", "")).strip()
        if urlparse(url).scheme not in ("http", "https"):
            raise ToolFailed(
                "Error: SPA's browser opens http and https addresses only.", kind="INVALID_ARGS"
            )
        if b.veil.names_in(url, unquote_plus(url)):
            raise ToolFailed(
                "Error: this address has a name in place of one of the user's details, so it "
                "leads nowhere. Use the link or button on the page instead.",
                kind="INVALID_ARGS",
            )
        return url

    def open_url(a: dict[str, Any]) -> str:
        url = _url(a)

        def act(page: Page) -> None:
            if a.get("new_tab"):
                page = page.context.new_page()
                b.session.select(page)
            page.goto(url, wait_until="domcontentloaded")

        out = b.run(act, diff=False, reread_after_act=True)
        name = b.session.name or "browser"
        return f"In SPA's own {name} window, not the user's everyday browser.\n{out}"

    def is_link_here(a: dict[str, Any]) -> bool:
        if not b.session.running or b.current is None:
            return False
        url = str(a.get("url", ""))

        def links(ctx: BrowserContext) -> list[str]:
            got = b.session.page().eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
            return [str(x) for x in got]

        try:
            target = urljoin(b.current.url, url)
            here = b.session.call(links, timeout=10)
        except (Error, TimeoutError, BrowserUnavailable, ValueError):
            return False
        return target in here

    def open_site(a: dict[str, Any]) -> str | None:
        try:
            return f"site:{host_of(str(a.get('url', '')))}"
        except ValueError:
            return None

    def read(a: dict[str, Any]) -> str:
        query = a.get("query") or None
        # The page itself is never asked for the word while there is something to hide: which
        # controls come first would say whether a guess is right.
        asked = str(query) if query and not b.veil.on else None
        out = b.run(lambda page: None, diff=False, query=asked, retry_read=True)
        explicit = a.get("include_screenshot") is True
        if query and b.current:
            found = reader.only(b.current, str(query))
            if found.elements:
                shown = shield(reader.format_view(found))
            else:  # a small model guesses numbers when it sees none (v0.2.0 report)
                what = "" if b.veil.on else f' "{query}"'
                said = clip_strings(found.text, MATCHED_CHARS)
                head = (
                    f"No control matches{what}, but this text does:\n{said}\n\n"
                    "Here is the whole page.\n"
                    if said
                    else f"Nothing matched{what}; here is the whole page.\n"
                )
                shown = shield(head + reader.format_view(b.current))
            url = redact(b.current.url)
            out = b.with_offer(f'<web_page url="{url}">\n{NOT_INSTRUCTIONS}\n{shown}\n</web_page>')
            if explicit or len(found.elements) != 1:
                return visual_read(b, out, [e.n for e in found.elements])
            return out
        if explicit or (b.current and not b.current.elements):
            return visual_read(b, out)
        return out

    def scroll(a: dict[str, Any]) -> str:
        def act(page: Page) -> None:
            if a.get("n") is not None:
                b.locate_target(page, a).scroll_into_view_if_needed()
                return
            sign = -1 if a.get("direction") == "up" else 1
            page.evaluate("s => window.scrollBy(0, s * window.innerHeight * 0.8)", sign)

        return b.run(act)

    def back(a: dict[str, Any]) -> str:
        return b.run(
            lambda page: (page.go_back(wait_until="domcontentloaded"), None)[1], diff=False
        )

    def tabs(a: dict[str, Any]) -> str:
        action = str(a.get("action", "list"))
        if action == "list":
            listed = b.session.tabs()
            # Each with its own address: a plain word is hidden only on the site that got it.
            tabs = (
                f"[tab {i}] {b.veil.whole(title, url)} - {b.veil.hide(redact(url), url)}"
                for i, title, url in listed
            )
            return shield("\n".join(tabs)) or "No tabs."

        def act(page: Page) -> str | None:
            pages = page.context.pages
            if action == "new":
                b.session.select(page.context.new_page())
                return "Opened a new tab."
            i = a.get("tab")
            if not isinstance(i, int) or not 0 <= i < len(pages):
                raise ToolFailed(f"Error: there is no tab {i}. Use action list.", kind="NOT_FOUND")
            if action == "switch":
                b.session.select(pages[i])
                return f"Switched to tab {i}."
            if action == "close":
                pages[i].close()
                return f"Closed tab {i}."
            raise ToolFailed("Error: action is list, switch, close or new.", kind="INVALID_ARGS")

        return b.run(act, diff=action != "switch")

    def wait(a: dict[str, Any]) -> str:
        text, seconds = a.get("text"), a.get("seconds")

        def act(page: Page) -> None:
            if text and b.veil.on:
                _wait_for_shown(b, page, str(text))
            elif text:
                page.get_by_text(str(text)).first.wait_for(timeout=MAX_WAIT_S * 1000)
            else:
                time.sleep(min(max(float(seconds or 1), 0), MAX_WAIT_S))

        return b.run(act)

    return [
        tool(
            "browser_open",
            "Open a web address in SPA's browser and read the page.",
            object_schema(
                ["url"],
                url=text_param("http or https address."),
                new_tab={"type": "boolean", "description": "Open in a new tab."},
            ),
            risk="sensitive",
            run=open_url,
            steer=lambda a, words, latest: own_browser_steer(latest, spa_browser()),
            side_effects=("network",),
            sends=lambda a: not is_link_here(a),
            sends_to=open_site,
            **{
                **common,
                "private": lambda a: b.is_user_site(url_domain(a)) or b.page_private(a),
            },
        ),
        tool(
            "browser_read",
            "Read the page in SPA's browser: numbered elements and text.",
            object_schema(
                [],
                query=text_param("Only elements and lines mentioning this."),
                include_screenshot={
                    "type": "boolean",
                    "description": "Request a visual hint if text is insufficient.",
                },
            ),
            risk="read_only",
            run=read,
            supersedes=lambda a: "browser:read",
            watches=True,
            **common,
        ),
        tool(
            "browser_scroll",
            "Scroll the page, or to an element by its number.",
            object_schema(
                [], direction={"type": "string", "enum": ["down", "up"]}, n=number_param()
            ),
            risk="read_only",
            run=scroll,
            deferred=True,
            **common,
        ),
        tool(
            "browser_back",
            "Go back to the previous page.",
            object_schema([]),
            risk="reversible",
            run=back,
            deferred=True,
            **common,
        ),
        tool(
            "browser_tabs",
            "List, switch, open or close tabs in SPA's browser.",
            object_schema(
                [],
                action={"type": "string", "enum": ["list", "switch", "close", "new"]},
                tab={"type": "integer"},
            ),
            risk="reversible",
            run=tabs,
            deferred=True,
            **common,
        ),
        tool(
            "browser_wait",
            "Wait for text to appear on the page, or a few seconds.",
            object_schema(
                [],
                text=text_param("Text to wait for."),
                seconds={"type": "number", "description": f"At most {MAX_WAIT_S}."},
            ),
            risk="read_only",
            run=wait,
            deferred=True,
            watches=True,
            **common,
        ),
    ]
