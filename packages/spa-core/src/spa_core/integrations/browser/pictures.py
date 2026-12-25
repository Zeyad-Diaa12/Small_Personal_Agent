"""Whether SPA's browser shows a saved detail right now. Then the model gets no picture of it: a
picture can't be searched for a value the way text can (ADR-0077)."""

from __future__ import annotations

from concurrent.futures import CancelledError

from playwright.sync_api import Error, Page

from spa_core.integrations.browser.session import BrowserSession, BrowserUnavailable
from spa_core.integrations.browser.veil import LIVE, Veil

WHY = "No picture: SPA's browser shows the user's saved details. Work from the text."
ANSWER_SECONDS = 5.0


def page_shows(veil: Veil, page: Page) -> bool:
    """On the browser's thread. A page that can't be read counts as showing one."""
    if not veil.on:
        return False
    try:
        for frame in page.frames:
            if veil.shows(frame.evaluate(LIVE), page.url, frame.url):
                return True
    except Error:
        return True
    return False


def browser_shows(veil: Veil, session: BrowserSession) -> bool:
    """From any thread, over every tab. No answer in time counts as showing one."""
    if not veil.on or not session.running:
        return False
    try:
        return session.call(
            lambda ctx: any(page_shows(veil, page) for page in ctx.pages), timeout=ANSWER_SECONDS
        )
    except (Error, BrowserUnavailable, TimeoutError, CancelledError):
        return True
