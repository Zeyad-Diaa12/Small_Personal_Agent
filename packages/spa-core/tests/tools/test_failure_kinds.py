"""What SPA's own tools say a failure is (ADR-0075): one case for each tool file, and which of
them may be tried again. The words are not read to sort them."""

from __future__ import annotations

import http.client
import socket
import subprocess
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from spa_core.storage.memory import Memory
from spa_core.storage.skills import SkillStore
from spa_core.tools import changes
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin import clipboard, net_guard, web
from spa_core.tools.builtin.apps import app_tools
from spa_core.tools.builtin.archive import archive_tools
from spa_core.tools.builtin.files import file_tools
from spa_core.tools.builtin.memory import memory_tools
from spa_core.tools.builtin.shell import shell_tools
from spa_core.tools.builtin.skills import skill_tools
from spa_core.tools.builtin.watches import watch_tools
from spa_core.tools.builtin.web import web_tools


def _named(tools: list[Any]) -> dict[str, Any]:
    return {t.name: t for t in tools}


def _said(run: Any, *args: Any) -> ToolFailed:
    with pytest.raises(ToolFailed) as failed:
        run(*args)
    return failed.value


def test_files_say_what_is_missing_and_what_cannot_be_read(tmp_path: Path) -> None:
    files = _named(file_tools(lambda: []))
    gone = _said(files["read_file"].run, {"path": str(tmp_path / "missing.txt")})
    assert (gone.kind, gone.retry, gone.target) == ("NOT_FOUND", "no", "missing.txt")
    binary = tmp_path / "picture.bin"
    binary.write_bytes(b"\x00\x01\x02")
    assert _said(files["read_file"].run, {"path": str(binary)}).kind == "ENVIRONMENT_MISSING"
    relative = _said(files["read_file"].run, {"path": "notes.txt"})
    assert relative.kind == "INVALID_ARGS"  # tools.base's own check


def test_a_change_of_source_is_a_failed_check(tmp_path: Path) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("a", encoding="utf-8")
    assert _said(changes.verify_source, source, "an older version").kind == "VERIFICATION_FAILED"


def test_apps_and_archives_say_what_was_wrong(tmp_path: Path) -> None:
    apps = _named(app_tools())
    assert _said(apps["open_url"].run, {"url": "ftp://example.org/a"}).kind == "INVALID_ARGS"
    prepare = _named(archive_tools())["zip_files"].prepare
    gone = _said(
        prepare, {"paths": [str(tmp_path / "gone")], "destination": str(tmp_path / "a.zip")}
    )
    assert (gone.kind, gone.target) == ("NOT_FOUND", "gone")


def test_commands_skills_and_memory_say_what_they_refused(tmp_path: Path) -> None:
    run = _named(shell_tools(lambda: [str(tmp_path)]))["run_command"].run
    assert _said(run, {"command": " ", "folder": str(tmp_path)}).kind == "INVALID_ARGS"
    elevated = _said(run, {"command": "sudo true", "folder": str(tmp_path)})
    assert elevated.kind == "PERMISSION_OR_LOCKED"
    skills = _named(skill_tools(SkillStore(tmp_path / "skills"), lambda: []))
    assert _said(skills["use_skill"].run, {"name": "report"}).kind == "NOT_FOUND"
    memory = Memory(tmp_path / "memory.db")
    try:
        kept = _named(memory_tools(memory, lambda m, p: None))
        assert _said(kept["forget"].run, {"id": 999}).kind == "NOT_FOUND"
        # A refused secret is not an argument to correct, so it gets no kind.
        assert _said(kept["remember"].run, {"text": "my password is hunter2"}).kind is None
    finally:
        memory.close()


def test_watches_say_whether_the_call_the_name_or_the_card_was_wrong() -> None:
    class Refusing:
        def __getattr__(self, name: str) -> Any:
            def refuse(*args: Any, **kwargs: Any) -> Any:
                raise ValueError("That watch no longer exists.")

            return refuse

    service: Any = Refusing()
    watches = _named(watch_tools(lambda: service, lambda: (False, "")))
    assert _said(watches["propose_watch"].run, {}).kind == "INVALID_ARGS"
    assert _said(watches["remove_watch"].prepare, {"watch": "news"}).kind == "NOT_FOUND"
    stale = {"_id": "1", "_version": 1, "watch": "news", "details": ""}
    assert _said(watches["remove_watch"].run, stale).kind == "VERIFICATION_FAILED"


def test_a_search_that_is_checked_for_a_person_is_not_tried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(web, "public_get", lambda url: "<div id='anomaly-modal'></div>")
    checked = _said(_named(web_tools())["web_search"].run, {"query": "tides"})
    assert (checked.kind, checked.retry) == ("EXTERNAL_RATE_OR_BLOCK", "no")


def _http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.org/a", code, "No", Message(), None)


class _Failing:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    def open(self, request: Any, timeout: float = 0) -> Any:
        raise self.error


@pytest.mark.parametrize(
    ("error", "kind", "retry"),
    [
        (TimeoutError("timed out"), "EXTERNAL_RATE_OR_BLOCK", "read"),
        (urllib.error.URLError(TimeoutError()), "EXTERNAL_RATE_OR_BLOCK", "read"),
        (ConnectionResetError(), "EXTERNAL_RATE_OR_BLOCK", "read"),
        (http.client.RemoteDisconnected("closed"), "EXTERNAL_RATE_OR_BLOCK", "read"),
        (_http(503), "EXTERNAL_RATE_OR_BLOCK", "read"),
        (_http(429), "EXTERNAL_RATE_OR_BLOCK", "no"),
        (_http(403), "EXTERNAL_RATE_OR_BLOCK", "no"),
        (_http(404), "NOT_FOUND", "no"),
        (_http(400), None, "no"),
        (urllib.error.URLError(socket.gaierror(11001, "no host")), "EXTERNAL_RATE_OR_BLOCK", "no"),
        (ConnectionRefusedError(), "EXTERNAL_RATE_OR_BLOCK", "no"),
        (OSError(28, "No space left on device"), None, "no"),
    ],
)
def test_only_a_read_that_may_work_in_a_moment_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, error: OSError, kind: str | None, retry: str
) -> None:
    monkeypatch.setattr(net_guard, "check_public_url", lambda url: None)
    monkeypatch.setattr(net_guard, "_WATCH_OPENER", _Failing(error))
    read = _said(net_guard.public_get, "https://example.org/a")
    assert (read.kind, read.retry, read.target) == (kind, retry, "example.org")

    def download() -> None:
        with net_guard.public_open("https://example.org/a"):
            pass

    assert _said(download).retry == "no"  # a download writes a file


@pytest.mark.parametrize(("read", "retry"), [(True, "read"), (False, "no")])
def test_only_reading_the_clipboard_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, read: bool, retry: str
) -> None:
    def hang(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("clipboard", 15)

    monkeypatch.setattr(subprocess, "run", hang)
    with pytest.raises(ToolFailed) as failed:
        clipboard._run(["clipboard"], read=read)
    assert (failed.value.kind, failed.value.retry) == ("EXTERNAL_RATE_OR_BLOCK", retry)
