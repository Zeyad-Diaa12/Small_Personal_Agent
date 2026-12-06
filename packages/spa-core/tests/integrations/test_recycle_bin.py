"""The real Windows Recycle Bin (ADR-0045 §6). The only test that touches it: it recycles its own
file in a temporary folder and puts it back, so the bin ends as it started."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from spa_core.integrations import recycle_bin

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the Recycle Bin is Windows-only")


def test_recycle_and_restore_a_file(tmp_path: Path) -> None:
    rb = recycle_bin.default_bin()
    f = tmp_path / "spa-recycle-test.txt"
    f.write_text("restore me", encoding="utf-8")
    if not rb.can_recycle(f):
        pytest.skip("this drive has no Recycle Bin")
    record = rb.recycle(f)
    try:
        assert not f.exists()
        assert record and rb.holds(record)
        assert recycle_bin.read_record(Path(record)).casefold() == str(f).casefold()
    finally:
        if record and rb.holds(record):
            rb.restore(record, f)
    assert f.read_text(encoding="utf-8") == "restore me"
    assert not rb.holds(record)


def test_network_paths_have_no_recycle_bin() -> None:
    assert not recycle_bin.default_bin().can_recycle(Path(r"\\server\share\file.txt"))


def test_other_systems_have_no_recycle_bin() -> None:
    assert not recycle_bin.NoBin().can_recycle(Path("/home/user/file.txt"))
