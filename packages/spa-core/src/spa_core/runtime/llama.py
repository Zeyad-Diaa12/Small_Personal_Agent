"""Runs the local model: starts and supervises ``llama-server`` (ADR-0024 §2)."""

from __future__ import annotations

import contextlib
import dataclasses
import http.client
import os
import secrets
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

from spa_model import OpenAICompatBackend

from spa_core.config import ModelSettings
from spa_core.runtime.gguf import GgufError, read_gguf
from spa_core.runtime.hardware import total_ram
from spa_core.runtime.setup import available_runtime, is_gpu_build, is_vulkan
from spa_core.runtime.sizing import CHECKPOINTS, MIB, prompt_cache_bytes, ram_bytes, shape_of
from spa_core.shared.urls import is_loopback_url

Status = dict[str, Any]
ON_CPU = (
    "Running on the processor: the graphics card could not load the model "
    "(details in llama-server-gpu.log). A newer graphics driver may help."
)
LOAD_DEADLINE_S = 180.0
"""How long one llama-server start may take to load the model before SPA gives up."""
WARM_WAIT_S = 2 * LOAD_DEADLINE_S + 15.0
"""The longest a task waits for the model to wake: a graphics-card attempt, the processor
fallback after it, and the connection check (ADR-0058)."""
_WAIT_SLICE_S = 0.25
EXIT_WAIT_S = 2.0
"""How long a server that dropped a request may take to end before it counts as alive."""
MAX_IMAGE_TOKENS = 640
"""Without Flash Attention the vision encoder needs memory for every pair of image patches. Past
about 900 tokens that left the graphics card: 19 s for one screenshot instead of 0.7 s (measured
2026-12-12, ADR-0033 note)."""


class _LoadFailed(RuntimeError):
    """llama-server stopped while it loaded the model."""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _any_image_size(projector: Path) -> bool:
    """Whether this projector turns a larger image into more tokens (Qwen). Others use a fixed
    number, which is already small."""
    try:
        return str(read_gguf(projector).metadata.get("clip.projector_type") or "").startswith(
            "qwen"
        )
    except (GgufError, OSError):
        return False


def server_args(binary: Path, m: ModelSettings, port: int) -> list[str]:
    """The llama-server command line for these settings (ADR-0024, ADR-0033)."""
    args = [
        str(binary), "-m", str(Path(m.gguf_path).absolute()), "--alias", m.alias,
        "--host", "127.0.0.1", "--port", str(port),
        "-ngl", str(m.gpu_layers), "-c", str(m.context), "--jinja",
        "--reasoning", "on" if m.reasoning else "off",
        "--parallel", "1",  # one task at a time: the whole context is the task's
    ]  # fmt: skip
    if m.device:
        args += ["--device", m.device]
    if is_vulkan(binary):
        # Vulkan's Flash Attention changed the model's answers on this build (ADR-0033), and
        # a quantized V cache needs Flash Attention, so the cache stays f16 here.
        args += ["-fa", "off"]
    elif m.cache_type == "q8_0":
        args += ["-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"]
    if m.threads:
        args += ["-t", str(m.threads)]
    if m.sees_images():
        args += ["--mmproj", str(Path(m.projector()).absolute())]
        if is_vulkan(binary) and _any_image_size(Path(m.projector())):
            args += ["--image-max-tokens", str(MAX_IMAGE_TOKENS)]
    return args


def server_env(binary: Path, m: ModelSettings, key: str) -> dict[str, str]:
    """llama-server's environment: its key, and how much memory old prompts may take (ADR-0074).
    The limits are variables, not flags: an older llama-server that the user chose ignores a
    variable it does not know but stops at such a flag. A value the user set for this computer
    wins."""
    layers = m.gpu_layers if is_gpu_build(binary) else 0
    try:
        shape = shape_of(read_gguf(Path(m.gguf_path)))
        model_ram = ram_bytes(shape, m.context, m.cache_type, layers)
        if m.sees_images() and not layers:
            model_ram += Path(m.projector()).stat().st_size
    except (GgufError, OSError):
        shape, model_ram = None, 0
    room = prompt_cache_bytes(shape, m.context, m.cache_type, ram=total_ram(), model_ram=model_ram)
    limits = {
        "LLAMA_ARG_CACHE_RAM": str(room // MIB),
        "LLAMA_ARG_CTX_CHECKPOINTS": str(CHECKPOINTS),
    }
    return {**limits, **os.environ, "LLAMA_API_KEY": key}


def missing_detail(binary: Path | None, m: ModelSettings) -> str:
    """What stops the model from starting, in words the Model page shows; "" if nothing."""
    if not m.gguf_path:
        return "No model is chosen yet. Choose one in Settings, Model."
    if not Path(m.gguf_path).is_file():
        return f"The model file {Path(m.gguf_path).name} is not on this computer."
    if binary is None:
        return "The llama.cpp runtime is not installed."
    return ""


class LlamaServer:
    """Owns the llama-server child process. ``on_status`` is called on every change."""

    def __init__(self, log_dir: Path, on_status: Callable[[Status], None]) -> None:
        self._log_dir = log_dir
        self._on_status = on_status
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        self._generation = 0
        self._settings: ModelSettings | None = None
        # The process SPA started that last got ready, and its generation.
        self._served: tuple[int, subprocess.Popen[bytes]] | None = None
        self.backend: OpenAICompatBackend | None = None
        self.status: Status = {"state": "stopped", "alias": None, "detail": ""}

    @property
    def pid(self) -> int | None:
        """PID of the live managed child, when there is one."""
        with self._lock:
            return self._proc.pid if self._proc and self._proc.poll() is None else None

    @property
    def generation(self) -> int:
        """Goes up with every start, stop and park: take it before a request, to ask afterwards
        whether the server that got it has died."""
        return self._generation

    def _set(self, state: str, alias: str | None, detail: str = "", *, reason: str = "") -> None:
        self.status = {"state": state, "alias": alias, "detail": detail}
        if reason:
            self.status["reason"] = reason
        self._changed.notify_all()
        self._on_status(dict(self.status))

    def start(self, settings: ModelSettings) -> None:
        """Release the model lock during health checks and server startup."""
        with self._lock:
            self._settings = deepcopy(settings)
            self._launch(self._settings)

    def _launch(self, settings: ModelSettings, *, warming: bool = False) -> None:
        self._generation += 1
        generation = self._generation
        old, self._proc = self._proc, None
        self.backend = None
        self._set("warming" if warming else "starting", settings.alias, "Loading the model")
        threading.Thread(target=self._start, args=(settings, generation, old), daemon=True).start()

    def unload(self, reason: str = "idle") -> None:
        """Release a managed model while retaining the settings needed to wake it."""
        with self._lock:
            settings = self._settings
            if settings is None or settings.external_url or self.status["state"] != "ready":
                return
            self._generation += 1
            child, self._proc = self._proc, None
            self.backend = None
            self._set("standby", settings.alias, reason=reason)
        # Outside the lock, as in stop(): status and pid reads don't wait on the process.
        self._terminate(child)

    def ensure_warm(
        self, timeout_s: float = WARM_WAIT_S, cancelled: Callable[[], bool] | None = None
    ) -> bool:
        """Join an existing startup or wake the managed server from standby. The wait ends
        early when ``cancelled`` turns true (Stop or the kill switch); loading goes on."""
        with self._changed:
            if self.status["state"] == "standby" and self._settings is not None:
                self._launch(self._settings, warming=True)
            generation = self._generation
            deadline = time.monotonic() + timeout_s
            while (
                self.status["state"] in {"starting", "warming"} and self._generation == generation
            ):
                left = deadline - time.monotonic()
                if left <= 0 or (cancelled is not None and cancelled()):
                    break
                self._changed.wait(min(_WAIT_SLICE_S, left))
            return self._generation == generation and self.status["state"] == "ready"

    def restart_if_dead(self, generation: int) -> bool:
        """Start the server again when the process of ``generation`` ended by itself and nothing
        has happened since: never after a stop, a switch of models, parking or a speed test, and
        never a server SPA didn't start. Whether it was started (ADR-0075)."""
        with self._lock:
            served = self._served
            if served is None or served[0] != generation or generation != self._generation:
                return False
        with contextlib.suppress(subprocess.TimeoutExpired):
            served[1].wait(EXIT_WAIT_S)  # a crash closes connections a moment before it ends
        with self._lock:
            # A process that has not ended is alive, however slow.
            if served[1].poll() is None or generation != self._generation or self._settings is None:
                return False
            log = self._log_dir / "llama-server.log"
            with contextlib.suppress(OSError):  # keep what it said about its end
                log.replace(self._log_dir / "llama-server-crash.log")
            self._launch(self._settings)
            return True

    def _start(
        self,
        m: ModelSettings,
        generation: int,
        old: subprocess.Popen[bytes] | None,
    ) -> None:
        self._terminate(old)
        try:
            if m.external_url:
                # Prompts must stay on this computer (local-first): no model server elsewhere.
                if not is_loopback_url(m.external_url):
                    self._publish(
                        generation, "error", m.alias,
                        "SPA only uses a model server on this computer (localhost).",
                    )  # fmt: skip
                    return
                self._connect(m, generation, m.external_url.rstrip("/"))
                return
            binary = available_runtime(self._log_dir, m.llama_server)
            problem = missing_detail(binary, m)
            if binary is None or problem:
                self._publish(generation, "missing", m.alias, problem)
                return
            try:
                self._run(m, generation, binary)
            except _LoadFailed:
                if not (m.gpu_layers > 0 and is_gpu_build(binary)):
                    raise RuntimeError("llama-server exited. See llama-server.log.") from None
                # The GPU could not load the model (an old or broken driver, too little GPU
                # memory): keep its log and run on the processor (2026-12-05).
                log = self._log_dir / "llama-server.log"
                with self._lock:
                    if self._generation != generation:
                        return
                    log.replace(self._log_dir / "llama-server-gpu.log")
                cpu = available_runtime(self._log_dir, "") or binary
                on_cpu = dataclasses.replace(m, gpu_layers=0, device="", llama_server=str(cpu))
                try:
                    self._run(on_cpu, generation, cpu, note=ON_CPU)
                except _LoadFailed:
                    raise RuntimeError("llama-server exited. See llama-server.log.") from None
        except (OSError, RuntimeError, ValueError) as exc:
            self._publish(generation, "error", m.alias, str(exc))

    def _run(self, m: ModelSettings, generation: int, binary: Path, note: str = "") -> None:
        """Start llama-server and serve until it stops. ``_LoadFailed`` if it stopped while
        loading the model; RuntimeError if it stopped later."""
        proc = None
        try:
            port = free_port()
            key = secrets.token_urlsafe(32)
            args, env = server_args(binary, m, port), server_env(binary, m, key)
            with self._lock:
                if self._generation != generation:
                    return
                with (self._log_dir / "llama-server.log").open("wb") as log:
                    proc = subprocess.Popen(  # noqa: S603 - approved local server binary
                        args, cwd=binary.parent, stdout=log, stderr=subprocess.STDOUT,
                        env=env,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )  # fmt: skip
                self._proc = proc

            deadline = time.monotonic() + LOAD_DEADLINE_S
            while self._generation == generation and time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise _LoadFailed
                if _healthy(port):
                    self._connect(m, generation, f"http://127.0.0.1:{port}/v1", key, note)
                    proc.wait()
                    raise RuntimeError("llama-server exited. See llama-server.log.")
                time.sleep(0.25)
            if self._generation == generation:
                raise RuntimeError("llama-server did not become ready in 3 minutes.")
        finally:
            if proc is not None:
                with self._lock:
                    owned = self._proc is proc
                    if owned:
                        self._proc = None
                if owned:
                    self._terminate(proc)

    def _connect(
        self,
        m: ModelSettings,
        generation: int,
        base_url: str,
        key: str | None = None,
        note: str = "",
    ) -> None:
        try:
            backend = OpenAICompatBackend(
                m.alias, base_url, api_key=key, engine="llama.cpp", supports_thinking=True
            )
            backend.check(timeout_s=5)
        except Exception as exc:
            raise RuntimeError(f"Cannot reach the local model server: {exc}") from exc
        with self._lock:
            if self._generation == generation:
                self.backend = backend
                self._served = (generation, self._proc) if self._proc else None
                self._set("ready", m.alias, note)

    def _publish(self, generation: int, state: str, alias: str, detail: str) -> None:
        with self._lock:
            if self._generation == generation:
                self.backend = None
                self._set(state, alias, detail)

    @staticmethod
    def _terminate(proc: subprocess.Popen[bytes] | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def stop(self, state: str = "stopped", detail: str = "") -> None:
        """Stop the model. ``state`` "measuring" says it is paused for the speed test."""
        with self._lock:
            self._generation += 1
            child, self._proc = self._proc, None
            self.backend = None
            self._set(state, None, detail)
        self._terminate(child)


def _healthy(port: int) -> bool:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/health")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()
