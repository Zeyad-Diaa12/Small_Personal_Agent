"""Model file downloads: Hugging Face only, checked against the catalog's SHA-256 (ADR-0030)."""

from __future__ import annotations

import hashlib
import io
import threading
from http.client import HTTPResponse
from pathlib import Path
from typing import cast

import pytest
from spa_core.runtime import downloads
from spa_core.runtime.downloads import DownloadFailed, Downloads, FileSpec, fetch, fetch_resumable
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


class Response(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200, content_range: str = "") -> None:
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Range": content_range}


def test_resume_download_and_verify_cache(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(downloads, "CHUNK", 256)
    target = tmp_path / "m.gguf"
    paused = False

    def pause_first_block(done: int, _total: int) -> None:
        nonlocal paused
        paused = done > 0

    def open_from(_url: str, offset: int) -> HTTPResponse:
        if offset:
            assert offset == 256
            response = Response(DATA[offset:], 206, f"bytes {offset}-{len(DATA) - 1}/{len(DATA)}")
        else:
            response = Response(DATA)
        return cast(HTTPResponse, response)

    with pytest.raises(DownloadFailed, match="paused"):
        fetch_resumable(spec(), target, pause_first_block, lambda: paused, lambda: None, open_from)
    assert downloads.saved_download(spec(), target) == (False, 256)
    fetch_resumable(spec(), target, lambda d, t: None, lambda: False, lambda: None, open_from)
    assert target.read_bytes() == DATA
    assert downloads.saved_download(spec(), target) == (True, 0)

    def unexpected_network(_url: str, _offset: int) -> HTTPResponse:
        raise AssertionError("a verified saved model should reuse local data")

    fetch_resumable(
        spec(), target, lambda d, t: None, lambda: False, lambda: None, unexpected_network
    )


def test_invalid_saved_model_does_not_start_a_download(tmp_path: Path) -> None:
    target = tmp_path / "m.gguf"
    target.write_bytes(b"x" * len(DATA))

    def unexpected_network(_url: str, _offset: int) -> HTTPResponse:
        raise AssertionError("a failed saved-file check requires another confirmation")

    with pytest.raises(DownloadFailed, match="saved file failed verification"):
        fetch_resumable(
            spec(), target, lambda d, t: None, lambda: False, lambda: None, unexpected_network
        )
    assert not target.exists()


def test_resuming_with_invalid_range_keeps_partial_file(tmp_path: Path) -> None:
    target = tmp_path / "m.gguf"
    part = downloads._part_path(spec(), target)
    part.write_bytes(DATA[:100])

    def mismatch(_url: str, offset: int) -> HTTPResponse:
        assert offset == 100
        return cast(HTTPResponse, Response(DATA[15:], 206, f"bytes 15-{len(DATA) - 1}/{len(DATA)}"))

    with pytest.raises(DownloadFailed, match="unexpected range"):
        fetch_resumable(spec(), target, lambda d, t: None, lambda: False, lambda: None, mismatch)
    assert not target.exists() and part.read_bytes() == DATA[:100]


def test_corrupt_resumed_model_never_becomes_available(tmp_path: Path) -> None:
    target = tmp_path / "m.gguf"
    downloads._part_path(spec(), target).write_bytes(b"z" * len(DATA))

    def unexpected_network(_url: str, _offset: int) -> HTTPResponse:
        raise AssertionError("complete partial file should be checked before the network")

    with pytest.raises(DownloadFailed, match="verification"):
        fetch_resumable(
            spec(), target, lambda d, t: None, lambda: False, lambda: None, unexpected_network
        )
    assert not list(tmp_path.iterdir())


def test_every_catalog_model_has_a_checked_projector() -> None:
    for model in CATALOG:
        p = PROJECTORS[model.alias]
        assert p.url.startswith("https://huggingface.co/") and len(p.sha256) == 64
        assert p.local.endswith(".gguf") and p.local != model.file and p.size > 100_000_000
    assert len({p.local for p in PROJECTORS.values()}) == len(PROJECTORS)


def test_first_run_selects_and_configures_verified_files(tmp_path, monkeypatch):
    from spa_core.app import Application
    from spa_core.runtime import setup

    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(setup, "supported", lambda: True)
    app = Application(tmp_path)
    planned = app.inference_setup("qwen")
    # The CPU build, and the Vulkan build for GPUs (ADR-0033).
    assert planned["runtime_bytes"] == setup.RUNTIME.size + setup.RUNTIME_VULKAN.size
    assert planned["model_bytes"] == setup.WEIGHTS["qwen3.5-2b"].size

    model_path = tmp_path / "models" / setup.WEIGHTS["qwen3.5-2b"].local
    server_path = tmp_path / "runtime" / "llama-server.exe"
    started = []

    def install(archive, folder):
        assert archive.is_file()
        server_path.touch()
        return server_path

    def complete(files, on_progress, on_done, on_failed, *, on_verify):
        assert [item for item, _ in files] == [
            setup.RUNTIME, setup.RUNTIME_VULKAN, setup.WEIGHTS["qwen3.5-2b"],
        ]  # fmt: skip
        for item, path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"verified fixture")
            on_progress(item, item.size, item.size)
        on_done()
        return True

    monkeypatch.setattr(app.downloads, "start_many", complete)
    monkeypatch.setattr(setup, "install_runtime", install)
    monkeypatch.setattr(app.model, "start", started.append)
    measured = []
    monkeypatch.setattr(app, "start_measure", lambda by="user": measured.append(by))
    assert app.start_inference_setup("qwen") == {"started": True}
    assert app.settings.model.gguf_path == str(model_path)
    assert app.settings.model.llama_server == str(server_path)
    assert len(started) == 1 and app.setup_status["state"] == "configured"
    assert measured == ["setup"]  # the confirmed setup ends with the speed test
