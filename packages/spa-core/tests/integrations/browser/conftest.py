"""Fixtures for SPA's browser (ADR-0040): local test pages and a headless session.

Tests never open real websites; pages are served from this folder on 127.0.0.1. Tests marked
``browser`` drive a real Edge or Chrome, headless, and are skipped when neither is installed.
"""

from __future__ import annotations

import functools
import os
import shutil
import threading
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PAGES = Path(__file__).parent / "pages"


def _installed() -> bool:
    places = [
        Path(os.environ.get(v, "")) / sub
        for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
        for sub in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")
    ]
    names = ("microsoft-edge", "google-chrome", "google-chrome-stable")
    return any(p.is_file() for p in places) or any(shutil.which(n) for n in names)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if _installed():
        return
    skip = pytest.mark.skip(reason="neither Edge nor Chrome is installed")
    for item in items:
        if "browser" in item.keywords:
            item.add_marker(skip)


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def local_site() -> Iterator[str]:
    """The test pages, served on 127.0.0.1 at a free port; yields the base URL."""
    handler = functools.partial(_Quiet, directory=str(PAGES))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def session(tmp_path: Path):
    """A headless SPA browser session with its own profile; records the user's sites."""
    from spa_core.integrations.browser.session import BrowserSession

    seen: list[str] = []
    s = BrowserSession(tmp_path / "profile", on_user_site=seen.append, headless=True)
    s.seen = seen  # type: ignore[attr-defined]
    try:
        yield s
    finally:
        s.close()
