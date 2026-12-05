"""SPA's own browser (ADR-0040 §1): installed Edge (else Chrome) with SPA's profile.

Playwright's sync objects belong to the thread that made them, so one worker thread owns
Playwright and the browser, and every use goes through ``call``. The browser starts on first
use and starts again if the user closed its window. SPA never downloads a browser.
"""

from __future__ import annotations

import ipaddress
import queue
import shutil
import threading
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Error, Frame, Page, Playwright, sync_playwright

T = TypeVar("T")

CHANNELS = ("msedge", "chrome")
ACTION_TIMEOUT_MS = 20_000
# Second-level labels under a country code: "bbc.co.uk" is one site, not "co.uk".
SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "edu", "ac"})


class BrowserUnavailable(Exception):
    """Neither Edge nor Chrome could be started."""


def registrable_domain(url: str) -> str:
    """The site a URL belongs to: ``mail.google.com`` -> ``google.com``; "" for no host."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if not host:
        return ""
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    if labels[-2] in SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


class BrowserSession:
    """One Edge (or Chrome) window with SPA's own profile folder."""

    def __init__(
        self,
        profile: Path,
        *,
        on_user_site: Callable[[str], None] = lambda domain: None,
        headless: bool = False,
        channels: tuple[str, ...] = CHANNELS,
    ) -> None:
        self.profile = Path(profile)
        self.channel: str | None = None
        # Set by the browser tools while they act; pages loaded while it is False were opened
        # by the user, so their sites count as the user's own (ADR-0040 §2).
        self.task_running = False
        self._on_user_site = on_user_site
        self._headless = headless
        self._channels = channels
        self._jobs: queue.Queue[tuple[Callable[[BrowserContext], Any], Future[Any]] | None] = (
            queue.Queue()
        )
        self._thread: threading.Thread | None = None
        self._start = threading.Lock()
        self._pw: Playwright | None = None
        self._ctx: BrowserContext | None = None
        self._closed = True
        self._active: Page | None = None
        self._pid: int | None = None
        self._page_hooks: list[Callable[[Page], None]] = []

    # ---- from any thread -------------------------------------------------------------------
    def call(self, fn: Callable[[BrowserContext], T], timeout: float = 120.0) -> T:
        """Run ``fn`` with the browser context on the browser's own thread."""
        if threading.current_thread() is self._thread:
            return fn(self._context())
        with self._start:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="spa-browser", daemon=True)
                self._thread.start()
        done: Future[T] = Future()
        self._jobs.put((fn, done))
        try:
            return done.result(timeout)
        except TimeoutError:
            done.cancel()  # still queued: it never runs; already running: it finishes
            raise

    def cancel_pending(self) -> None:
        """Drop the jobs that have not started (Cancel, the kill switch). A job already
        running finishes."""
        stop = False
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                break
            if job is None:
                stop = True
            else:
                job[1].cancel()
        if stop:
            self._jobs.put(None)

    def tabs(self) -> list[tuple[int, str, str]]:
        """Open tabs as (index, title, url)."""
        return self.call(lambda ctx: [(i, p.title(), p.url) for i, p in enumerate(ctx.pages)])

    def pid(self) -> int | None:
        """The browser's process id, so computer use can tell SPA's window apart (§5)."""
        return self._pid

    @property
    def running(self) -> bool:
        return not self._closed

    def close(self) -> None:
        """Close the browser (SPA quits, or browser use is turned off)."""
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._jobs.put(None)
            thread.join(15)

    def on_page(self, hook: Callable[[Page], None]) -> None:
        """Run ``hook`` on every tab, the user's own included, on the browser's thread. Add
        hooks before the browser starts."""
        self._page_hooks.append(hook)

    def show(self) -> None:
        """Open SPA's browser window for the user (to sign in), or bring it to the front."""
        self.call(lambda ctx: self.page().bring_to_front(), timeout=60)

    def clear_data(self) -> bool:
        """Close the browser and delete SPA's profile: its sign-ins and history (§2). False
        when some of it is still there (a file another program holds open)."""
        self.close()
        if self._thread is not None and self._thread.is_alive():
            return False  # the browser did not close, so its files are still open
        shutil.rmtree(self.profile, ignore_errors=True)
        return not self.profile.exists()

    # ---- on the browser's thread -----------------------------------------------------------
    def page(self) -> Page:
        """The tab SPA works in; a new one if none is open. If the user closed the window and
        Playwright has not heard yet, the browser starts again (nothing has been done yet)."""
        try:
            return self._live_page()
        except Error:
            self._closed, self._active = True, None
            return self._live_page()

    def _live_page(self) -> Page:
        ctx = self._context()
        if self._active is None or self._active.is_closed() or self._active not in ctx.pages:
            self._active = ctx.pages[-1] if ctx.pages else ctx.new_page()
        self._active.title()  # one round trip: fails if the window is gone
        return self._active

    def select(self, page: Page) -> None:
        self._active = page

    def _loop(self) -> None:
        try:
            while (job := self._jobs.get()) is not None:
                fn, done = job
                if not done.set_running_or_notify_cancel():
                    continue
                try:
                    done.set_result(fn(self._context()))
                except BaseException as exc:
                    done.set_exception(exc)
        finally:
            self._shutdown()

    def _context(self) -> BrowserContext:
        if self._ctx is not None and not self._closed:
            return self._ctx
        if self._pw is None:
            self._pw = sync_playwright().start()
        failures: list[str] = []
        for channel in self._channels:
            try:
                ctx = self._pw.chromium.launch_persistent_context(
                    str(self.profile),
                    channel=channel,
                    headless=self._headless,
                    no_viewport=not self._headless,
                    accept_downloads=True,
                    args=["--no-first-run", "--no-default-browser-check"],
                )
            except Error as exc:
                failures.append(f"{channel}: {str(exc).strip().splitlines()[0]}")
                continue
            self._opened(ctx, channel)
            return ctx
        raise BrowserUnavailable(
            "SPA's browser needs Microsoft Edge or Google Chrome. Neither could be started: "
            + "; ".join(failures)
        )

    def _opened(self, ctx: BrowserContext, channel: str) -> None:
        self._ctx, self._closed, self.channel, self._active = ctx, False, channel, None
        ctx.set_default_timeout(ACTION_TIMEOUT_MS)
        ctx.on("close", lambda _: setattr(self, "_closed", True))
        ctx.on("page", self._watch)
        for page in ctx.pages:
            self._watch(page)
        self._pid = None
        try:
            if ctx.browser is not None:
                info = ctx.browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")
                procs = info.get("processInfo", [])
                ids = [int(p["id"]) for p in procs if p.get("type") == "browser"]
                self._pid = ids[0] if ids else None
        except Error:
            self._pid = None

    def _watch(self, page: Page) -> None:
        self._active = page
        page.on("framenavigated", lambda frame: self._navigated(page, frame))
        for hook in self._page_hooks:
            hook(page)

    def user_signed_in(self) -> None:
        """The user signed in to the site in SPA's tab and pressed Continue: it counts as one
        of their sites (§2). A closed browser records nothing."""
        try:
            url = self.call(lambda ctx: self.page().url, timeout=10)
        except (Error, BrowserUnavailable, TimeoutError):
            return
        domain = registrable_domain(url)
        if domain:
            self._on_user_site(domain)

    def _navigated(self, page: Page, frame: Frame) -> None:
        if frame is page.main_frame and not self.task_running:
            domain = registrable_domain(frame.url)
            if domain:
                self._on_user_site(domain)

    def _shutdown(self) -> None:
        try:
            if self._ctx is not None and not self._closed:
                self._ctx.close()
        except Error:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Error:
            pass
        self._ctx, self._pw, self._closed, self._active, self._pid = None, None, True, None, None
