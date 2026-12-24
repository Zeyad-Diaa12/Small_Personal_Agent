"""SPA's own browser (ADR-0040 §1): the browser the user chose (ADR-0042), with SPA's profile.

Playwright's sync objects belong to the thread that made them, so one worker thread owns
Playwright and the browser, and every use goes through ``call``. The browser starts on first
use and starts again if the user closed its window. SPA never downloads a browser.
"""

from __future__ import annotations

import queue
import shutil
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Error, Frame, Page, Playwright, sync_playwright

from spa_core.integrations.browser import cookies
from spa_core.integrations.browser.installed import Launch
from spa_core.shared.urls import SECOND_LEVEL, registrable_domain

__all__ = [
    "ACTION_TIMEOUT_MS",
    "CHANNELS",
    "CHANNEL_NAMES",
    "SECOND_LEVEL",
    "BrowserSession",
    "BrowserUnavailable",
    "registrable_domain",
]

T = TypeVar("T")

CHANNELS = ("msedge", "chrome")
CHANNEL_NAMES = {"msedge": "Microsoft Edge", "chrome": "Google Chrome"}
ACTION_TIMEOUT_MS = 20_000


class BrowserUnavailable(Exception):
    """The chosen browser could not be started (or is open for the user to sign in)."""


class BrowserSession:
    """One window of the chosen browser with SPA's own profile folder (ADR-0042)."""

    def __init__(
        self,
        profile: Path,
        *,
        on_user_site: Callable[[str], None] = lambda domain: None,
        headless: bool = False,
        channels: tuple[str, ...] = CHANNELS,
        launches: Callable[[], list[Launch]] | None = None,
    ) -> None:
        self.profile = Path(profile)
        self.channel: str | None = None
        # Which browser to start, and SPA's profile for it (ADR-0042): the user's choice.
        self._launches = launches or (
            lambda: [Launch(CHANNEL_NAMES.get(c, c), self.profile, channel=c) for c in channels]
        )
        # The browser now running, as the user and the model see it ("Microsoft Edge").
        self.name: str | None = None
        # A plain window of the browser, open for the user to sign in (ADR-0042 §3).
        self._signing_in: subprocess.Popen[bytes] | None = None
        # Set by the browser tools while they act; pages loaded while it is False were opened
        # by the user, so their sites count as the user's own (ADR-0040 §2).
        self.task_running = False
        self.cancels = 0  # how often work here was cancelled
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
        running finishes, unless it looks at ``cancels`` between its steps."""
        self.cancels += 1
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

    def clear_data(self, folders: list[Path] | None = None) -> bool:
        """Close the browser and delete SPA's profiles: their sign-ins and history (§2; every
        browser's, ADR-0042). False when some of it is still there (a file another program
        holds open, or the window for signing in)."""
        self.close()
        if (self._thread is not None and self._thread.is_alive()) or self.signing_in:
            return False  # the browser did not close, so its files are still open
        folders = folders or [self.profile]
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
        return not any(f.exists() for f in folders)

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
        if self.signing_in:
            raise BrowserUnavailable(
                "SPA's browser is open for the user to sign in. When they close that window, "
                "SPA can use it again. Tell the user."
            )
        if self._pw is None:
            self._pw = sync_playwright().start()
        failures: list[str] = []
        choices = self._launches()
        for launch in choices:
            try:
                ctx = self._pw.chromium.launch_persistent_context(
                    str(launch.profile),
                    channel=launch.channel,
                    executable_path=str(launch.executable) if launch.executable else None,
                    headless=self._headless,
                    no_viewport=not self._headless,
                    accept_downloads=True,
                    args=["--no-first-run", "--no-default-browser-check"],
                )
            except Error as exc:
                failures.append(f"{launch.name}: {str(exc).strip().splitlines()[0]}")
                continue
            self._opened(ctx, launch.channel or launch.name.lower())
            self.name, self.profile = launch.name, launch.profile
            return ctx
        wanted = (
            " or ".join(c.name for c in choices) or "the chosen browser, which is not installed"
        )
        raise BrowserUnavailable(
            f"SPA's browser could not start {wanted}"
            + (f": {'; '.join(failures)}" if failures else ".")
            + " Choose another browser in Settings > Browser."
        )

    @property
    def signing_in(self) -> bool:
        """Whether the plain window for signing in is still open."""
        return self._signing_in is not None and self._signing_in.poll() is None

    def sign_in(self, url: str = "") -> str:
        """Close SPA's controlled window and open the chosen browser as a normal program, with
        no automation, on SPA's profile, so sites such as Google accept the sign-in (ADR-0042
        §3). Returns the browser's name."""
        if self.signing_in:
            return self.name or ""
        launch = next((x for x in self._launches() if x.program is not None), None)
        if launch is None or launch.program is None:
            raise BrowserUnavailable("The chosen browser is not installed on this computer.")
        self.close()
        if self._thread is not None and self._thread.is_alive():
            raise BrowserUnavailable("SPA's browser is busy. Try again when the task is done.")
        launch.profile.mkdir(parents=True, exist_ok=True)
        args = [
            str(launch.program),
            f"--user-data-dir={launch.profile}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if urlparse(url).scheme in ("http", "https"):
            args.append(url)
        self._signing_in = subprocess.Popen(args)  # noqa: S603 - the installed browser, no shell
        self.name, self.profile = launch.name, launch.profile
        return launch.name

    def _profile_now(self) -> tuple[str, Path]:
        """The browser and profile SPA uses now: the open one, else the first it would start."""
        if self.running:
            return self.name or "", self.profile
        first = next(iter(self._launches()), None)
        return (first.name, first.profile) if first else (self.name or "", self.profile)

    def signed_in_sites(self) -> tuple[str, dict[str, int]]:
        """Which sites have cookies in SPA's profile, and how many (ADR-0050); never a value."""
        if self.signing_in:
            raise BrowserUnavailable("Close the sign-in window first.")
        name, profile = self._profile_now()
        if self.running:
            hosts = self.call(lambda ctx: [str(c.get("domain", "")) for c in ctx.cookies()])
            return name, cookies.count_sites(hosts)
        return name, cookies.sites_in_profile(profile)

    def sign_out_of(self, domain: str) -> int:
        """Delete one site's cookies from SPA's profile; returns how many there were."""
        site = cookies.check_site(domain)
        if self.signing_in:
            raise BrowserUnavailable("Close the sign-in window first.")
        if not self.running:
            return cookies.forget_site(self._profile_now()[1], site)

        def clear(ctx: BrowserContext) -> int:
            mine = [c for c in ctx.cookies() if cookies.site_of(str(c.get("domain", ""))) == site]
            for host in {str(c.get("domain", "")) for c in mine}:
                ctx.clear_cookies(domain=host)
            return len(mine)

        return self.call(clear)

    def wait_sign_in_closed(self) -> None:
        """Block until the user closes the normal window opened by ``sign_in``."""
        window = self._signing_in
        if window is not None:
            window.wait()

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
