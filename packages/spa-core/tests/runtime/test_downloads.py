"""Model file downloads: Hugging Face only, checked against the catalog's SHA-256 (ADR-0030)."""

from __future__ import annotations

import hashlib
import io
import threading
from pathlib import Path

import pytest
from spa_core.runtime import downloads
from spa_core.runtime.downloads import DownloadFailed, Downloads, FileSpec, fetch
from spa_core.runtime.profiles import CATALOG, PROJECTORS

DATA = b"projector bytes " * 1000


def spec(data: bytes = DATA, repo: str = "org/Model-GGUF") -> FileSpec:
    return FileSpec(repo, "mmproj.gguf", len(data), hashlib.sha256(data).hexdigest(), "m.gguf")


def serve(data: bytes):
    return lambda url: io.BytesIO(data)


def test_a_good_file_lands_and_reports_progress(tmp_path: Path) -> None:
    seen: list[int] = []
    path = fetch(spec(), tmp_path / "m.gguf", lambda d, t: seen.append(d), opener=serve(DATA))
    assert path.read_bytes() == DATA and seen[-1] == len(DATA)
    assert not (tmp_path / "m.gguf.part").exists()


def test_a_file_that_fails_its_checksum_is_deleted(tmp_path: Path) -> None:
    with pytest.raises(DownloadFailed, match="checksum"):
        fetch(spec(), tmp_path / "m.gguf", opener=serve(DATA + b"tampered"))
    assert list(tmp_path.iterdir()) == []


def test_cancel_stops_and_cleans_up(tmp_path: Path) -> None:
    with pytest.raises(DownloadFailed, match="cancelled"):
        fetch(spec(), tmp_path / "m.gguf", cancelled=lambda: True, opener=serve(DATA))
    assert list(tmp_path.iterdir()) == []


def test_only_hugging_face(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    evil = spec()
    monkeypatch.setattr(FileSpec, "url", property(lambda s: "http://example.com/x.gguf"))
    with pytest.raises(DownloadFailed, match=r"only downloads from huggingface\.co"):
        fetch(evil, tmp_path / "m.gguf", opener=serve(DATA))


def test_one_download_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Event()
    finished = threading.Event()

    def slow(s, dest, progress, cancelled):
        gate.wait(5)
        dest.write_bytes(b"x")
        return dest

    monkeypatch.setattr(downloads, "fetch", slow)
    jobs = Downloads()
    got: list[Path] = []

    def done(p: Path) -> None:
        got.append(p)
        finished.set()

    assert jobs.start(spec(), tmp_path / "a.gguf", lambda d, t: None, done, print)
    assert not jobs.start(spec(), tmp_path / "b.gguf", lambda d, t: None, done, print)
    assert jobs.current() == {"file": "m.gguf", "done": 0, "total": len(DATA)}
    gate.set()
    assert finished.wait(5) and got == [tmp_path / "a.gguf"] and jobs.current() is None


def test_every_catalog_model_has_a_checked_projector() -> None:
    for model in CATALOG:
        p = PROJECTORS[model.alias]
        assert p.url.startswith("https://huggingface.co/") and len(p.sha256) == 64
        assert p.local.endswith(".gguf") and p.local != model.file and p.size > 100_000_000
    assert len({p.local for p in PROJECTORS.values()}) == len(PROJECTORS)
