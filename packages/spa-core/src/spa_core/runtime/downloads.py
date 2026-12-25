"""Downloading model files the user asked for (ADR-0020, ADR-0030).

Files come from Hugging Face and pinned llama.cpp releases over HTTPS after user
confirmation. SPA checks each file against the catalog SHA-256 before using it. A failed
download is deleted. Requests use a plain GET with a generic User-Agent.
"""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import stat
import tempfile
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from http.client import HTTPException, HTTPResponse
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_HOSTS = frozenset({"huggingface.co"})
CHUNK = 1 << 20
Progress = Callable[[int, int], None]
PAUSED = "Download paused."


class DownloadFailed(Exception):
    pass


@dataclass(frozen=True)
class FileSpec:
    """A file SPA knows how to fetch and check."""

    repo: str  # Hugging Face repository, e.g. "unsloth/Qwen3.5-4B-GGUF"
    file: str  # its name in the repository
    size: int  # bytes
    sha256: str
    local: str  # the name it gets next to the model file
    revision: str = "main"
    release_url: str = ""

    @property
    def url(self) -> str:
        return (
            self.release_url
            or f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.file}"
        )


class _DownloadRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        target = urlparse(newurl)
        host = target.hostname or ""
        source = urlparse(req.full_url).hostname or ""
        github = {
            "github.com",
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        }
        # Hugging Face serves large files from its CDNs (cdn-lfs*.hf.co, *.xethub.hf.co, and
        # the older cdn-lfs.huggingface.co). The SHA-256 check is what makes a file trusted.
        huggingface = host == "huggingface.co" or host.endswith((".hf.co", ".huggingface.co"))
        allowed = host in github if source in github else huggingface
        if target.scheme != "https" or target.username is not None or not allowed:
            raise DownloadFailed("The download redirected to an unexpected server.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, offset: int = 0) -> HTTPResponse:  # pragma: no cover - replaced in tests
    headers = {"User-Agent": "SPA", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, headers=headers)  # noqa: S310
    return urllib.request.build_opener(_DownloadRedirects()).open(request, timeout=15)


def _validate_source(spec: FileSpec) -> None:
    parsed = urlparse(spec.url)
    github_release = spec.release_url and spec.release_url.startswith(
        "https://github.com/ggml-org/llama.cpp/releases/download/"
    )
    if parsed.scheme != "https" or (parsed.hostname not in ALLOWED_HOSTS and not github_release):
        raise DownloadFailed(
            "SPA only downloads from huggingface.co and pinned llama.cpp releases."
        )


def fetch(
    spec: FileSpec,
    dest: Path,
    progress: Progress = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    opener: Callable[[str], object] = _open,
) -> Path:
    """Download ``spec`` to ``dest`` (through ``dest.part``) and check its SHA-256."""
    _validate_source(spec)
    if cancelled():
        raise DownloadFailed("Download cancelled.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest.parent).free < spec.size:
        raise DownloadFailed("There is not enough free disk space for this download.")
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as file:
        part = Path(file.name)
    digest = hashlib.sha256()
    done = 0
    try:
        with opener(spec.url) as response, part.open("wb") as out:  # type: ignore[attr-defined]
            while chunk := response.read(CHUNK):
                if cancelled():
                    raise DownloadFailed("Download cancelled.")
                done += len(chunk)
                if done > spec.size:
                    raise DownloadFailed("The download exceeded its expected size and checksum.")
                out.write(chunk)
                digest.update(chunk)
                progress(done, spec.size)
        if cancelled():
            raise DownloadFailed("Download cancelled.")
        if done != spec.size or digest.hexdigest() != spec.sha256.lower():
            raise DownloadFailed("The file did not match its checksum, so SPA deleted it.")
        part.replace(dest)
        return dest
    except OSError as exc:
        raise DownloadFailed(f"The download failed: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)


def part_path(spec: FileSpec, dest: Path) -> Path:
    """Where a download that can go on later keeps what it has."""
    return dest.with_name(f".{dest.name}.{spec.sha256[:16]}.part")


def _size(path: Path) -> int:
    try:
        file = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISREG(file.st_mode):
        raise DownloadFailed(f"SPA cannot use the saved file {path.name}.")
    return file.st_size


def saved_download(spec: FileSpec, dest: Path) -> tuple[bool, int]:
    """Return an on-disk candidate and partial size for display. Activation verifies the SHA."""
    try:
        saved = _size(dest) == spec.size
        partial = min(spec.size, _size(part_path(spec, dest)))
    except (DownloadFailed, OSError):
        return False, 0
    return saved, partial


def fetch_resumable(
    spec: FileSpec,
    dest: Path,
    progress: Progress,
    cancelled: Callable[[], bool],
    verifying: Callable[[], None],
    opener: Callable[[str, int], HTTPResponse] = _open,
) -> Path:
    """Verify an existing file or fetch a range into SPA's private model cache."""
    _validate_source(spec)
    part = part_path(spec, dest)

    def checkpoint() -> None:
        if cancelled():
            raise DownloadFailed(PAUSED)

    def valid(path: Path) -> bool:
        verifying()
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                checkpoint()
                digest.update(chunk)
        checkpoint()
        return digest.hexdigest() == spec.sha256.lower()

    checkpoint()
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if _size(dest) == spec.size:
            if valid(dest):
                return dest
            dest.unlink()
            raise DownloadFailed(
                "The saved file failed verification. Choose Retry setup to download it."
            )

        done = _size(part)
        if done > spec.size:
            part.unlink()
            done = 0
        if done < spec.size:
            if shutil.disk_usage(dest.parent).free < spec.size - done:
                raise DownloadFailed("Free more disk space on this PC and try again.")
            with opener(spec.url, done) as response:
                if response.status == 200:
                    if shutil.disk_usage(dest.parent).free + done < spec.size:
                        raise DownloadFailed("Free more disk space to restart this download.")
                    done = 0
                elif response.status != 206 or response.headers.get("Content-Range") != (
                    f"bytes {done}-{spec.size - 1}/{spec.size}"
                ):
                    raise DownloadFailed("The download server sent an unexpected range. Try again.")
                progress(done, spec.size)
                with part.open("ab" if done else "wb") as out:
                    while chunk := response.read(CHUNK):
                        checkpoint()
                        done += len(chunk)
                        if done > spec.size:
                            break
                        out.write(chunk)
                        progress(done, spec.size)
        checkpoint()
        if done < spec.size:
            raise DownloadFailed("The connection ended early. Resume to continue the download.")
        if done > spec.size or not valid(part):
            part.unlink(missing_ok=True)
            raise DownloadFailed("Model verification failed. Try downloading the file again.")
        part.replace(dest)
        return dest
    except (OSError, HTTPException) as exc:
        raise DownloadFailed(f"The download could not finish. Try again. {exc}") from exc


def remove_interrupted(data_folder: Path) -> None:
    """Delete what ``fetch`` was writing when SPA was closed or killed: up to 1 GB that nothing
    can use. For the start of SPA, before any download. A paused download has another name."""
    for folder in ("models", "models/projectors", "runtime"):
        for part in (data_folder / folder).glob("tmp????????.part"):
            with contextlib.suppress(OSError):
                part.unlink()


class Downloads:
    """At most one download at a time, in the background."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._job: dict[str, object] | None = None
        self._cancel = threading.Event()

    def current(self) -> dict[str, object] | None:
        with self._lock:
            return dict(self._job) if self._job else None

    def start(
        self,
        spec: FileSpec,
        dest: Path,
        on_progress: Progress,
        on_done: Callable[[Path], None],
        on_failed: Callable[[str], None],
    ) -> bool:
        return self.start_many(
            [(spec, dest)],
            lambda _, done, total: on_progress(done, total),
            lambda: on_done(dest),
            on_failed,
        )

    def start_many(
        self,
        files: list[tuple[FileSpec, Path]],
        on_progress: Callable[[FileSpec, int, int], None],
        on_done: Callable[[], None],
        on_failed: Callable[[str], None],
        *,
        on_verify: Callable[[FileSpec], None] | None = None,
    ) -> bool:
        """Run an approved set of downloads serially."""
        with self._lock:
            if self._job is not None:
                return False
            first = files[0][0] if files else None
            self._job = {"file": first.local, "done": 0, "total": first.size} if first else {}
            self._cancel.clear()

        def one(spec: FileSpec, dest: Path) -> None:
            with self._lock:
                self._job = {"file": spec.local, "done": 0, "total": spec.size}

            def progress(done: int, total: int) -> None:
                with self._lock:
                    if self._job is not None:
                        self._job["done"] = done
                on_progress(spec, done, total)

            if on_verify is None:
                fetch(spec, dest, progress, self._cancel.is_set)
            else:
                fetch_resumable(spec, dest, progress, self._cancel.is_set, partial(on_verify, spec))

        def run() -> None:
            try:
                for spec, dest in files:
                    one(spec, dest)
                if self._cancel.is_set():
                    raise DownloadFailed("Download cancelled.")
            except (DownloadFailed, OSError) as exc:
                self._finish()
                on_failed(str(exc))
                return
            self._finish()
            try:
                on_done()
            except (DownloadFailed, OSError, ValueError) as exc:
                on_failed(str(exc))

        threading.Thread(target=run, daemon=True).start()
        return True

    def cancel(self) -> None:
        self._cancel.set()

    def _finish(self) -> None:
        with self._lock:
            self._job = None
