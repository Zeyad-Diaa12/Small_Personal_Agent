"""The log rotates, ages out, survives a held file and can be cleared (ADR-0073)."""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from spa_core.storage import audit
from spa_core.storage.audit import AuditLog

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows file locking")


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "MAX_BYTES", 2000)


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _numbers(folder: Path) -> list[int]:
    """Every entry's number, over all log files, oldest file first."""
    out: list[int] = []
    for name in ("audit.3.jsonl", "audit.2.jsonl", "audit.1.jsonl", "audit.jsonl"):
        if (folder / name).exists():
            lines = (folder / name).read_text(encoding="utf-8").splitlines()
            out += [e["n"] for e in map(json.loads, lines) if "n" in e]
    return out


def _fill(log: AuditLog, numbers: range) -> None:
    for i in numbers:
        log.write("tool_check", n=i)


def _entry(days_ago: int, n: int) -> str:
    time = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    return json.dumps({"time": time, "kind": "tool_check", "n": n}) + "\n"


@contextmanager
def _held(path: Path) -> Iterator[None]:
    """Another program has the file open and shares it with nobody."""
    import ctypes

    assert sys.platform == "win32"  # the type checker runs on Linux too (CI)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    try:
        yield
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def test_the_log_keeps_four_files_and_drops_the_oldest(tmp_path: Path, small: None) -> None:
    _fill(AuditLog(tmp_path / "audit.jsonl"), range(400))
    assert _names(tmp_path) == ["audit.1.jsonl", "audit.2.jsonl", "audit.3.jsonl", "audit.jsonl"]
    assert all(p.stat().st_size <= 2000 for p in tmp_path.iterdir())
    kept = _numbers(tmp_path)
    assert kept == list(range(kept[0], 400))
    assert kept[0] > 0


def test_tail_reads_back_across_files(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(60))
    assert (tmp_path / "audit.1.jsonl").exists()
    assert [e["n"] for e in log.tail(50)] == list(range(10, 60))
    assert [e["n"] for e in log.tail(3)] == [57, 58, 59]


def test_entries_past_the_age_limit_go(tmp_path: Path) -> None:
    (tmp_path / "audit.1.jsonl").write_text(_entry(60, 0) + _entry(45, 1), encoding="utf-8")
    (tmp_path / "audit.jsonl").write_text(
        _entry(40, 2) + _entry(10, 3) + _entry(0, 4), encoding="utf-8"
    )
    log = AuditLog(tmp_path / "audit.jsonl")
    log.prune(30)
    assert _names(tmp_path) == ["audit.jsonl"]  # a file of old entries only is removed
    assert [e["n"] for e in log.tail()] == [3, 4]


@pytest.mark.parametrize(("days", "kept"), [(7, [3]), (90, [0, 1, 2, 3]), (0, [0, 1, 2, 3])])
def test_the_age_limit_is_the_one_the_user_chose(
    tmp_path: Path, days: int, kept: list[int]
) -> None:
    text = _entry(80, 0) + _entry(20, 1) + _entry(8, 2) + _entry(1, 3)
    (tmp_path / "audit.jsonl").write_text(text, encoding="utf-8")
    log = AuditLog(tmp_path / "audit.jsonl")
    log.prune(days)
    assert [e["n"] for e in log.tail()] == kept


def test_clear_removes_every_file_and_says_it_was_cleared(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(400))
    log.clear()
    assert _names(tmp_path) == ["audit.jsonl"]
    assert [e["kind"] for e in log.tail()] == ["log_cleared"]


def test_two_writers_lose_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "MAX_BYTES", 40_000)
    log = AuditLog(tmp_path / "audit.jsonl")
    writers = [
        threading.Thread(target=_fill, args=(log, range(start, start + 500))) for start in (0, 500)
    ]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    assert (tmp_path / "audit.1.jsonl").exists()
    assert sorted(_numbers(tmp_path)) == list(range(1000))


def test_a_log_that_cannot_be_written_never_fails_the_caller(tmp_path: Path) -> None:
    (tmp_path / "audit.jsonl").mkdir()
    log = AuditLog(tmp_path / "audit.jsonl")
    assert log.write("tool_check", tool="read_file")["kind"] == "tool_check"
    assert log.tail() == []
    log.prune(30)


def test_a_value_that_cannot_be_written_as_is_never_fails_the_caller(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    odd: Any = {"name": "half a letter \udcff", "path": tmp_path}
    log.write("tool_check", tool="read_file", detail=odd)
    assert [e["kind"] for e in log.tail()] == ["tool_check"]


@windows_only
def test_a_held_live_file_loses_nothing(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(400))
    with (tmp_path / "audit.jsonl").open("rb"):  # open for reading: it can't be moved
        _fill(log, range(400, 500))
        kept = [e["n"] for e in log.tail(500)]
    assert kept[-100:] == list(range(400, 500))
    assert len(kept) > 100  # the older files are still there
    log.write("tool_check", n=500)
    assert (tmp_path / "audit.jsonl").stat().st_size < 2000  # rotation resumes


@windows_only
def test_a_held_older_file_loses_no_history(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(400))
    before = _numbers(tmp_path)
    with (tmp_path / "audit.2.jsonl").open("rb"):
        _fill(log, range(400, 500))
    assert _numbers(tmp_path)[: len(before)] == before
    assert _numbers(tmp_path)[-100:] == list(range(400, 500))


@windows_only
def test_a_file_locked_by_another_program_never_fails_the_caller(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    log.write("instruction", text="first")
    with _held(tmp_path / "audit.jsonl"):
        log.write("tool_check", tool="read_file")
        log.prune(30)
        assert log.tail() == []
    log.write("task_completed")
    assert [e["kind"] for e in log.tail()] == ["instruction", "task_completed"]


@windows_only
def test_clear_says_so_when_a_file_keeps_its_entries(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(60))
    with _held(tmp_path / "audit.1.jsonl"), pytest.raises(OSError, match=r"audit\.1\.jsonl"):
        log.clear()


@windows_only
def test_clear_empties_a_file_that_can_only_be_emptied(tmp_path: Path, small: None) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    _fill(log, range(60))
    with (tmp_path / "audit.1.jsonl").open("rb"):
        log.clear()
        assert (tmp_path / "audit.1.jsonl").read_bytes() == b""
    assert [e["kind"] for e in log.tail()] == ["log_cleared"]
