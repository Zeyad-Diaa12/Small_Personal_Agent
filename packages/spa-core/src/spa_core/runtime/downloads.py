"""Downloading model files the user asked for (ADR-0020, ADR-0030).

Only from Hugging Face over HTTPS, only when the user pressed a button, one file at a time,
checked against the SHA-256 recorded in SPA's catalog before it is used. A file that fails
the check is deleted. Nothing about the user is sent: a plain GET with a generic User-Agent.
"""

from __future__ import annotations

import hashlib
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_HOSTS = frozenset({"huggingface.co"})
CHUNK = 1 << 20
Progress = Callable[[int, int], None]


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

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/main/{self.file}"


def _open(url: str):  # pragma: no cover - replaced in tests
    request = urllib.request.Request(url, headers={"User-Agent": "SPA"})  # noqa: S310 - https only
    return urllib.request.urlopen(request, timeout=60)  # noqa: S310 - https only, checked


def fetch(
    spec: FileSpec,
    dest: Path,
    progress: Progress = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    opener: Callable[[str], object] = _open,
) -> Path:
    """Download ``spec`` to ``dest`` (through ``dest.part``) and check its SHA-256."""
    parsed = urlparse(spec.url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise DownloadFailed(f"SPA only downloads from {', '.join(sorted(ALLOWED_HOSTS))}.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    done = 0
    try:
        with opener(spec.url) as response, part.open("wb") as out:  # type: ignore[attr-defined]
            while chunk := response.read(CHUNK):
                if cancelled():
                    raise DownloadFailed("Download cancelled.")
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(done, spec.size)
        if digest.hexdigest() != spec.sha256.lower():
            raise DownloadFailed("The file did not match its checksum, so SPA deleted it.")
        part.replace(dest)
        return dest
    except OSError as exc:
        raise DownloadFailed(f"The download failed: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)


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
        """Start downloading; False if one is already running."""
        with self._lock:
            if self._job is not None:
                return False
            self._job = {"file": spec.local, "done": 0, "total": spec.size}
            self._cancel.clear()

        def progress(done: int, total: int) -> None:
            with self._lock:
                if self._job is not None:
                    self._job["done"] = done
            on_progress(done, total)

        def run() -> None:
            try:
                path = fetch(spec, dest, progress, self._cancel.is_set)
            except DownloadFailed as exc:
                self._finish()
                on_failed(str(exc))
                return
            self._finish()
            on_done(path)

        threading.Thread(target=run, daemon=True).start()
        return True

    def cancel(self) -> None:
        self._cancel.set()

    def _finish(self) -> None:
        with self._lock:
            self._job = None
