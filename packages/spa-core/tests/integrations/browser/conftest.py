"""A headless SPA browser session for the browser tests (ADR-0040). The page server and the
rule that skips ``browser`` tests without Edge or Chrome are in tests/conftest.py."""

from __future__ import annotations

from pathlib import Path

import pytest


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
