"""The tabs open in each browser window (ADR-0081).

A window's title names only the tab that shows, so a page the user already had open was not found
and was opened a second time (2026-12-25). The names come from the browser's own frame, through
Windows UI Automation: the pages themselves are never looked into. Only for browsers whose private
windows SPA can tell. Windows only for now.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

from spa_core.integrations import win32_uia
from spa_core.integrations.browser import installed
from spa_core.integrations.cua_grounding import quote, tab_name

MAX_TABS = 50  # named in one answer, over all windows
MAX_NAME = 60
_WINDOW_LINE = re.compile(r"^- (?P<exe>.+?) \(pid \d+\) .*\[window_id: (?P<window>\d+)\]")


def lines(windows: Sequence[int]) -> list[str]:
    """The tabs of each browser window as the model reads them. "" for a window with fewer
    than two: its title says it all."""
    if not windows:
        return []
    # Side by side: Windows takes about half a second to open a browser's window (2026-12-25).
    with ThreadPoolExecutor(max_workers=min(len(windows), 8)) as pool:
        found = list(pool.map(win32_uia.tabs, windows))
    out, room = [], MAX_TABS
    for tabs in found:
        said, used = _line(tabs, room)
        room -= used
        out.append(said)
    return out


def _line(tabs: list[tuple[str, bool]], room: int) -> tuple[str, int]:
    """One window's tabs, at most ``room`` of them named, and how many are."""
    if len(tabs) < 2:
        return "", 0
    # The one that shows always gets a place.
    shown = sorted(tabs, key=lambda t: not t[1])[:room]
    named = [f"{quote(tab_name(n), MAX_NAME)}{' (showing now)' if on else ''}" for n, on in shown]
    if left := len(tabs) - len(shown):
        named.append(f"{left} more (read the window with a query to find one)")
    return f"{len(tabs)} tabs: {'; '.join(named)}", len(shown)


def with_tabs(listing: str) -> str:
    """The driver's list of windows, with the tabs under each browser window."""
    rows = listing.splitlines()
    found = [_WINDOW_LINE.match(row.strip()) for row in rows]
    at = [i for i, m in enumerate(found) if m and installed.kind_of(m["exe"])]
    said = lines([int(m["window"]) for i in at if (m := found[i])])
    for i, tabs in zip(at, said, strict=True):
        if tabs:
            rows[i] += f"\n  {tabs}"
    return "\n".join(rows)
