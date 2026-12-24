"""Saving files that another program may have open for a moment."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest
from spa_core.config import Settings, load_settings, replace_file, save_settings


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    return tmp_path


def _refuse(monkeypatch: pytest.MonkeyPatch, times: int) -> list[Path]:
    """The system refuses the first ``times`` replacements; returns the tries."""
    tries: list[Path] = []
    real = Path.replace

    def replace(self: Path, target: Path) -> Path:
        tries.append(self)
        if len(tries) <= times:
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr("spa_core.config.store.time.sleep", lambda _: None)
    return tries


def test_a_file_in_use_for_a_moment_is_replaced_all_the_same(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_settings(Settings(allowed_folders=["a"]))
    tries = _refuse(monkeypatch, 3)
    save_settings(Settings(allowed_folders=["b"]))
    assert len(tries) == 4
    assert load_settings().allowed_folders == ["b"]


def test_a_file_that_stays_in_use_is_reported_and_kept(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_settings(Settings(allowed_folders=["a"]))
    _refuse(monkeypatch, 99)
    with pytest.raises(PermissionError):
        save_settings(Settings(allowed_folders=["b"]))
    assert load_settings().allowed_folders == ["a"]
    assert [p.name for p in folder.iterdir()] == ["config.json"]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses here")
def test_windows_really_refuses_while_the_file_is_open(tmp_path: Path) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    old.write_text("old", encoding="utf-8")
    new.write_text("new", encoding="utf-8")
    opened = threading.Event()

    def read_slowly() -> None:
        with old.open("rb"):
            opened.set()
            time.sleep(0.1)

    reader = threading.Thread(target=read_slowly)
    reader.start()
    assert opened.wait(5)
    with pytest.raises(PermissionError):
        new.replace(old)
    replace_file(new, old)
    reader.join()
    assert old.read_text(encoding="utf-8") == "new"
