"""Browser management service (ADR-0040, ADR-0042)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_core.config import Settings
from spa_core.integrations.browser import installed
from spa_core.integrations.browser.session import BrowserSession, BrowserUnavailable
from spa_core.storage.audit import AuditLog

SITES_PER_MINUTE = 10  # new sites the user's own browsing may add (ADR-0041 note)


class BrowserService:
    """Manages SPA's browser status, user sign-in windows, profile clearing, and site list."""

    def __init__(
        self,
        folder: Path,
        browser: BrowserSession,
        *,
        get_settings: Callable[[], Settings],
        apply_settings: Callable[[Settings], None],
        settings_lock: threading.RLock,
        agent_busy: Callable[[], bool],
        audit: AuditLog,
    ) -> None:
        self._folder = folder
        self._browser = browser
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._settings_lock = settings_lock
        self._agent_busy = agent_busy
        self._audit = audit
        self._site_times: list[float] = []

    def add_user_site(self, domain: str) -> None:
        """Record a site the user visited in SPA's browser, rate-limited to prevent flooding."""
        with self._settings_lock:
            settings = self._get_settings()
            if domain and domain not in settings.user_sites:
                now = time.monotonic()
                self._site_times = [t for t in self._site_times if now - t < 60]
                if len(self._site_times) >= SITES_PER_MINUTE:
                    return
                self._site_times.append(now)
                data = settings.to_dict()
                data["user_sites"].append(domain)
                self._apply_settings(Settings.from_dict(data))

    def status(self) -> dict[str, Any]:
        """SPA's browser status for Settings > Browser (ADR-0040 §7)."""
        running = self._browser.running
        return {
            "running": running,
            "channel": self._browser.channel if running else None,
            "name": self._browser.name if running or self._browser.signing_in else None,
            "signing_in": self._browser.signing_in,
            "installed": [
                {"id": b, "name": installed.KINDS[b].name} for b in installed.installed()
            ],
            "user_sites": list(self._get_settings().user_sites),
        }

    def sign_in(self, url: str = "") -> dict[str, Any]:
        """Open a plain browser window on SPA's profile for sites refusing automation."""
        if not self._get_settings().browser_use:
            raise ValueError("Turn on browser use first.")
        if self._agent_busy():
            raise ValueError("SPA is using its browser for a task. Try again when it is done.")
        try:
            name = self._browser.sign_in(url.strip())
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        self._audit.write("browser_sign_in", by="user", browser=name)
        return self.status()

    def sign_in_for_task(self, url: str, on_closed: Callable[[], None]) -> dict[str, Any]:
        """The normal window for a sign-in a waiting task stopped at (ADR-0050). The task is
        waiting, so its browser is idle; ``on_closed`` runs when the user closes the window."""
        if not self._get_settings().browser_use:
            raise ValueError("Turn on browser use first.")
        try:
            name = self._browser.sign_in(url.strip())
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        self._audit.write("browser_sign_in", by="user", browser=name, for_task=True)

        def watch() -> None:
            self._browser.wait_sign_in_closed()
            on_closed()

        threading.Thread(target=watch, name="spa-sign-in-window", daemon=True).start()
        return self.status()

    def sites(self) -> dict[str, Any]:
        """The sites signed in on SPA's browser profile, for Settings > Browser (ADR-0050)."""
        try:
            name, counts = self._browser.signed_in_sites()
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        except OSError as exc:  # the store is held open by a window SPA does not control
            raise ValueError("Close SPA's browser windows, then try again.") from exc
        listed = [{"site": s, "cookies": n} for s, n in sorted(counts.items())]
        return {"browser": name, "sites": listed}

    def sign_out(self, site: str) -> dict[str, Any]:
        """Sign SPA's browser out of one site by deleting its cookies (ADR-0050)."""
        if self._agent_busy():
            raise ValueError("SPA is using its browser for a task. Try again when it is done.")
        try:
            removed = self._browser.sign_out_of(site)
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        except OSError as exc:
            raise ValueError("Close SPA's browser windows, then try again.") from exc
        self._audit.write("browser_signed_out", by="user", site=site, cookies=removed)
        return self.sites()

    def open_window(self) -> dict[str, Any]:
        """Open SPA's browser window so the user can sign in to their sites."""
        if not self._get_settings().browser_use:
            raise ValueError("Turn on browser use first.")
        try:
            self._browser.show()
        except BrowserUnavailable as exc:
            raise ValueError(str(exc)) from exc
        self._audit.write("browser_opened", by="user")
        return self.status()

    def stop_jobs(self) -> None:
        """Cancel queued browser actions on task cancel or kill switch."""
        self._browser.cancel_pending()

    def clear_data(self) -> dict[str, Any]:
        """Delete SPA's browser profile data while keeping the user's site list."""
        if self._agent_busy():
            raise ValueError("SPA is using its browser for a task. Try again when it is done.")
        if not self._browser.clear_data(installed.profiles(self._folder)):
            self._audit.write("browser_data_clear_failed", by="user")
            raise ValueError(
                "Some of SPA's browser data is still in use, so not all of it was deleted. "
                "Close SPA's browser window and try again."
            )
        self._audit.write("browser_data_cleared", by="user")
        return {"cleared": True}
