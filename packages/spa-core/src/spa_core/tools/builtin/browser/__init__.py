"""SPA's browser tools (ADR-0040 §3): open, read and act on pages in SPA's own browser."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.browser.veil import Veil
from spa_core.storage.web_profile import WebProfileStore
from spa_core.tools.base import Tool
from spa_core.tools.builtin.browser.covering import covered_tool
from spa_core.tools.builtin.browser.interaction import interaction_tools
from spa_core.tools.builtin.browser.navigation import navigation_tools
from spa_core.tools.builtin.browser.profile import Offer, Plan, profile_tool
from spa_core.tools.builtin.browser.profile_fill import fill_plan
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
    veil: Veil | None = None,
) -> list[Tool]:
    """Build SPA's browser tool suite over ``session``. ``veil`` hides the user's saved details
    in all these tools say."""
    runner = BrowserRunner(session, user_sites, allowed_folders, downloads, on_download, veil)
    runner.vision = vision
    return _suite(runner, spa_browser)


def browser_tools_now(
    session: BrowserSession,
    user_sites: Callable[[], list[str]],
    allowed_folders: Callable[[], list[str]],
    profile: WebProfileStore,
    *,
    veil: Veil,
    on_fill: Callable[[dict[str, Any]], object],
    vision: Callable[[], bool] = lambda: False,
    downloads: Callable[[], Path] = lambda: Path.home() / "Downloads",
    on_download: Callable[[dict[str, Any]], object] = lambda entry: None,
    spa_browser: Callable[[], str | None] = lambda: None,
    may_fill: Callable[[], bool] = lambda: True,
) -> Callable[[], list[Tool]]:
    """The same suite as it is at each moment: with ``browser_fill_profile`` while the user has
    saved details (ADR-0077). ``may_fill``: whether the running task may use that tool, so a page
    never points to a tool that would be refused."""
    runner = BrowserRunner(session, user_sites, allowed_folders, downloads, on_download, veil)
    runner.vision = vision
    runner.offer = Offer(profile, may_fill)
    always = _suite(runner, spa_browser)
    made: dict[str, list[Tool]] = {}  # by the profile's revision: its names are in the tool

    def fill(plan: Plan) -> str:
        return runner.run(lambda page: fill_plan(runner, page, plan, profile, on_fill))

    def now() -> list[Tool]:
        revision = profile.get().revision
        if (found := made.get(revision)) is None:
            tools = profile_tool(profile, runner.look_again, fill, _common(runner))
            found = [covered_tool(runner, t) for t in tools]
            made.clear()
            made[revision] = found
        return [*always, *found]

    return now


def _common(runner: BrowserRunner) -> dict[str, Any]:
    return {
        "companion_state": "browsing",
        "group": "browser",
        "untrusted": True,
        "private": runner.page_private,
    }


def _suite(runner: BrowserRunner, spa_browser: Callable[[], str | None]) -> list[Tool]:
    nav = navigation_tools(runner, _common(runner), spa_browser)
    inter = interaction_tools(runner, _common(runner))
    # Preserve the original tool order (core first: open, read, click, type, fill; then deferred).
    tools = [*nav[:2], *inter[:4], *nav[2:], inter[4]]
    return [covered_tool(runner, tool) for tool in tools]
