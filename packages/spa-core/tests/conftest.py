"""Shared fixtures for the spa-core tests."""

from __future__ import annotations

import contextlib
import functools
import os
import shutil
import threading
import time
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import Agent
from spa_core.config import Settings
from spa_core.policy import Grants, decide
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.tools import builtin_tools
from spa_core.tools.changes import use_bin
from spa_model import ScriptedBackend


class FolderBin:
    """A Recycle Bin in a temporary folder, so no test touches the user's real one (ADR-0045).
    Paths under ``no_bin`` act like a drive without a Recycle Bin."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.no_bin: list[Path] = []
        self._count = 0

    def can_recycle(self, path: Path) -> bool:
        return not any(path.is_relative_to(p) for p in self.no_bin)

    def recycle(self, path: Path) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._count += 1
        record = self.folder / f"$I{self._count:04d}"
        record.write_text(str(path), encoding="utf-8")
        shutil.move(path, self.folder / f"$R{self._count:04d}")
        return str(record)

    def holds(self, record: str) -> bool:
        return (
            Path(record).is_file() and Path(record).with_name("$R" + Path(record).name[2:]).exists()
        )

    def restore(self, record: str, to: Path) -> None:
        if to.exists():
            raise FileExistsError(str(to))
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(Path(record).with_name("$R" + Path(record).name[2:]), to)
        Path(record).unlink()


@pytest.fixture(autouse=True)
def recycle_bin(tmp_path: Path) -> Iterator[FolderBin]:
    """Every test gets its own Recycle Bin folder instead of the real one."""
    fake = FolderBin(tmp_path / "_recycle_bin")
    old = use_bin(fake)
    try:
        yield fake
    finally:
        use_bin(old)


@pytest.fixture(autouse=True)
def no_app_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting an app waits for its window; tests start none."""
    monkeypatch.setattr("spa_core.tools.builtin.apps.OPEN_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def no_real_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks Windows about the user's own windows, their screen or their cursor."""
    monkeypatch.setattr("spa_core.integrations.win32_uia._run", lambda job: None)
    monkeypatch.setattr("spa_core.integrations.win32_uia.inner_name", lambda window: "")
    monkeypatch.setattr("spa_core.integrations.private_windows._ASKED", {})
    monkeypatch.setattr("spa_core.integrations.displays.connected", lambda: [])


@pytest.fixture
def memory(tmp_path: Path) -> Memory:
    return Memory(tmp_path / "memory.db")


@pytest.fixture
def tools(memory: Memory):
    return {t.name: t for t in builtin_tools(memory, lambda: [])}


def _decide(tool, args, allowed=(), grants=None, overrides=None, **mode):
    """``mode`` passes ``mode``, ``tainted`` and ``trusted_sources`` through (ADR-0027)."""
    return decide(
        tool, args, allowed_folders=list(allowed), overrides=overrides or {},
        grants=grants or Grants(), forbidden=[Path("/sys-protected")], **mode,
    )  # fmt: skip


class Harness:
    def __init__(
        self, tmp_path: Path, script: Any, extra: Any = (), skills: Any = None, **more: Any
    ) -> None:
        """``script``: model replies in order, or a function of (messages, tools).
        ``extra``: more tools next to the built-in ones; ``skills``: a ``SkillBook``; ``more``:
        anything else the agent takes."""
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.changes: list[tuple[str, dict[str, Any]]] = []  # (task key, change), ADR-0045
        self.settings = Settings(allowed_folders=[str(tmp_path / "ok")])
        self.memory = Memory(tmp_path / "m.db")
        self.audit = AuditLog(tmp_path / "audit.jsonl")
        self.agent = Agent(
            settings=lambda: self.settings,
            backend=lambda: ScriptedBackend(script),
            tools=lambda: [
                *builtin_tools(self.memory, lambda: [], lambda m, p: self.agent.announce(m, p)),
                *extra,
            ],
            audit=self.audit,
            memory=self.memory,
            emit=lambda m, p: self.events.append((m, p)),
            save_always=self.settings.always_allow.append,
            skills=skills,
            record_change=lambda key, change: self.changes.append((key, change)),
            **more,
        )

    def wait_for(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for m, p in self.events:
                if m == method:
                    return p
            time.sleep(0.01)
        failed = [p.get("error") for m, p in self.events if m == "task.failed"]
        raise AssertionError(f"no {method}; got {[m for m, _ in self.events]} {failed}")

    def methods(self) -> list[str]:
        return [m for m, _ in self.events]


@pytest.fixture
def check():
    """The policy check with test defaults: ``check(tool, args, allowed=..., grants=...)``."""
    return _decide


@pytest.fixture
def harness(tmp_path: Path):
    """An agent with scripted model replies: ``harness([ModelResponse...])``."""
    return functools.partial(Harness, tmp_path)


# ---- SPA's browser (ADR-0040) ------------------------------------------------------------------
# Tests never open real websites: pages are served from tests/integrations/browser/pages on
# 127.0.0.1. Tests marked ``browser`` drive a real Edge or Chrome, headless, and are skipped
# when neither is installed.
PAGES = Path(__file__).parent / "integrations" / "browser" / "pages"


def _browser_installed() -> bool:
    places = [
        Path(os.environ.get(v, "")) / sub
        for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
        for sub in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")
    ]
    names = ("microsoft-edge", "google-chrome", "google-chrome-stable")
    return any(p.is_file() for p in places) or any(shutil.which(n) for n in names)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if _browser_installed():
        return
    skip = pytest.mark.skip(reason="neither Edge nor Chrome is installed")
    for item in items:
        if "browser" in item.keywords:
            item.add_marker(skip)


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@contextlib.contextmanager
def _serving(handler: type[SimpleHTTPRequestHandler]) -> Iterator[str]:
    """The test pages on 127.0.0.1 at a free port; yields the base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(PAGES)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def local_site() -> Iterator[str]:
    """The test pages, served on 127.0.0.1 at a free port; yields the base URL."""
    with _serving(_Quiet) as url:
        yield url


@pytest.fixture
def posting_site() -> Iterator[tuple[str, list[str]]]:
    """``local_site`` that also takes posts: the URL, and the name after ``/submit/`` of every
    post it got, so a test checks what really left the page. It refuses ``refused``, never
    answers ``dropped`` and takes ``moved`` but then leads to a page that is missing."""
    posted: list[str] = []

    class Handler(_Quiet):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            name = self.path.split("?", 1)[0].removeprefix("/submit/")
            posted.append(name)
            if name == "dropped":
                self.close_connection = True
                return
            said = b"Not accepted" if name == "refused" else b"Done, received"
            body = b"<!doctype html><title>Answer</title><h1>" + said + b"</h1>"
            self.send_response({"refused": 422, "moved": 303}.get(name, 200))
            if name == "moved":
                self.send_header("Location", "/missing.html")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with _serving(Handler) as url:
        yield url, posted
