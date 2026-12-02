"""Runs the local model: starts and supervises ``llama-server`` (ADR-0024 §2)."""

from __future__ import annotations

import socket
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spa_model import OpenAICompatBackend

from spa_core.config import ModelSettings

Status = dict[str, Any]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LlamaServer:
    """Owns the llama-server child process. ``on_status`` is called on every change."""

    def __init__(self, log_dir: Path, on_status: Callable[[Status], None]) -> None:
        self._log_dir = log_dir
        self._on_status = on_status
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self.backend: OpenAICompatBackend | None = None
        self.status: Status = {"state": "stopped", "alias": None, "detail": ""}

    def _set(self, state: str, alias: str | None, detail: str = "") -> None:
        self.status = {"state": state, "alias": alias, "detail": detail}
        self._on_status(dict(self.status))

    def start(self, settings: ModelSettings) -> None:
        """Start in the background; status goes starting -> ready | error."""
        threading.Thread(target=self._start, args=(settings,), daemon=True).start()

    def _start(self, m: ModelSettings) -> None:
        with self._lock:
            self._stop_locked()
            if m.external_url:
                self._connect(m, m.external_url.rstrip("/"))
                return
            problems = []
            if not m.llama_server or not Path(m.llama_server).is_file():
                problems.append("llama-server not found; set its path in Settings > Model")
            if not m.gguf_path or not Path(m.gguf_path).is_file():
                problems.append("model file (.gguf) not found; set it in Settings > Model")
            if problems:
                self._set("missing", m.alias, "; ".join(problems))
                return
            port = free_port()
            args = [
                m.llama_server, "-m", m.gguf_path, "--alias", m.alias,
                "--host", "127.0.0.1", "--port", str(port),
                "-ngl", str(m.gpu_layers), "-c", str(m.context), "--jinja",
                "--reasoning", "on" if m.reasoning else "off",
            ]  # fmt: skip
            if m.threads:
                args += ["-t", str(m.threads)]
            if m.sees_images():
                args += ["--mmproj", m.projector()]
            self._set("starting", m.alias, "loading the model")
            log = (self._log_dir / "llama-server.log").open("wb")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(  # noqa: S603 - the user's configured binary
                args, stdout=log, stderr=subprocess.STDOUT, creationflags=flags
            )
            base = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    self._set("error", m.alias, "llama-server exited; see llama-server.log")
                    self._proc = None
                    return
                if _healthy(base):
                    self._connect(m, base + "/v1")
                    return
                time.sleep(0.5)
            self._stop_locked()
            self._set("error", m.alias, "llama-server did not become ready in 3 minutes")

    def _connect(self, m: ModelSettings, base_url: str) -> None:
        try:
            backend = OpenAICompatBackend(m.alias, base_url, engine="llama.cpp")
            backend.check(timeout_s=10)
        except Exception as exc:
            self._set("error", m.alias, f"cannot reach the model server: {exc}")
            return
        self.backend = backend
        self._set("ready", m.alias, base_url)

    def _stop_locked(self) -> None:
        self.backend = None
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()
        self._set("stopped", None)


def _healthy(base: str) -> bool:
    try:
        with urllib.request.urlopen(base + "/health", timeout=2) as r:  # noqa: S310 - loopback
            return r.status == 200
    except OSError:
        return False
