"""SPA's browser tools (ADR-0040 §3): open, read and act on pages in SPA's own browser."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.integrations.browser.session import BrowserSession
from spa_core.tools.base import Tool
from spa_core.tools.builtin.browser.interaction import interaction_tools
from spa_core.tools.builtin.browser.navigation import navigation_tools
from spa_core.tools.builtin.browser.runner import SETTLE_MS as SETTLE_MS
from spa_core.tools.builtin.browser.runner import BrowserRunner


def browser_tools(
    session: BrowserSession,
    user_sites: Callable[[], list[str]],
    allowed_folders: Callable[[], list[str]],
    *,
    vision: Callable[[], bool] = lambda: False,
    downloads: Callable[[], Path] = lambda: Path.home() / "Downloads",
    on_download: Callable[[dict[str, Any]], object] = lambda entry: None,
    spa_browser: Callable[[], str | None] = lambda: None,
) -> list[Tool]:
    """Build SPA's browser tool suite over ``session``."""
    runner = BrowserRunner(session, user_sites, allowed_folders, downloads, on_download)
    runner.vision = vision
    common = {
        "companion_state": "browsing",
        "group": "browser",
        "untrusted": True,
        "private": runner.page_private,
    }
    nav = navigation_tools(runner, common, spa_browser)
    inter = interaction_tools(runner, common)
    # Preserve the original tool order (core first: open, read, click, type, fill; then deferred).
    return [*nav[:2], *inter[:4], *nav[2:], inter[4]]
