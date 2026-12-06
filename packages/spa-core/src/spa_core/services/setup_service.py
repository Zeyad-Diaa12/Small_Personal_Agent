"""Inference setup, runtime downloads, and on-device speed testing (ADR-0033)."""

from __future__ import annotations

import contextlib
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from spa_core.config import ModelSettings, Settings
from spa_core.runtime import benchmark, setup
from spa_core.runtime.downloads import PAUSED, Downloads, FileSpec, saved_download
from spa_core.runtime.hardware import Hardware, detect
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import CATALOG, CONTEXTS, Model, find_file, model_folders
from spa_core.services.model_service import runtimes_to_fetch
from spa_core.storage.audit import AuditLog


class InferenceSetupService:
    """Manages checked downloads of models/runtimes and the user-started speed test."""

    def __init__(
        self,
        folder: Path,
        model: LlamaServer,
        downloads: Downloads,
        *,
        get_settings: Callable[[], Settings],
        apply_settings: Callable[[Settings], None],
        settings_lock: threading.RLock,
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
        agent_busy: Callable[[], bool],
        closing: threading.Event,
        sized_settings: Callable[[Model, Path, int, Hardware, Path | None], dict[str, Any]],
        on_setup_measure: Callable[[], Any] | None = None,
    ) -> None:
        self._folder = folder
        self._model = model
        self._downloads = downloads
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._settings_lock = settings_lock
        self._audit = audit
        self._emit = emit
        self._agent_busy = agent_busy
        self._closing = closing
        self._sized_settings = sized_settings
        self._on_setup_measure = on_setup_measure or (lambda: self.start_measure(by="setup"))

        self.setup_status: dict[str, Any] = {"state": "idle"}
        self._setup_lock = threading.Lock()
        self.measure_status: dict[str, Any] = {"state": "idle"}
        self._measure_lock = threading.Lock()
        self._measure_cancel = threading.Event()

    def cancel_download(self) -> None:
        self._downloads.cancel()

    def plan(self, key: str) -> dict[str, Any]:
        """What setting up a catalog model (or family starter) would download."""
        alias = setup.weight_alias(key)
        model = self._get_settings().model
        runtime = setup.available_runtime(self._folder, model.llama_server)
        specs = setup.WEIGHTS
        models = self._folder / "models"
        choices = []
        for name, spec in specs.items():
            cached, partial = saved_download(spec, models / spec.local)
            family = next(m.family for m in CATALOG if m.alias == name)
            choices.append(
                {
                    "alias": name,
                    "family": family,
                    "bytes": spec.size,
                    "cached": cached,
                    "partial": partial,
                }
            )
        spec = specs[alias]
        runtime_bytes = runtime_partial = 0
        for needed in runtimes_to_fetch(self._folder, runtime is not None):
            runtime_bytes += needed.size
            runtime_partial += saved_download(needed, self._folder / "runtime" / needed.local)[1]
        return {
            "supported": bool(runtime) or setup.supported(),
            "runtime_bytes": runtime_bytes,
            "runtime_partial": runtime_partial,
            "model_bytes": spec.size,
            "model": spec.local,
            "model_source": spec.repo,
            "free_bytes": shutil.disk_usage(self._folder).free,
            "choices": choices,
            "status": self.setup_status,
        }

    def start_setup(self, key: str, context: int | None = None) -> dict[str, Any]:
        """Download missing model/runtime files after user confirmation, then activate."""
        alias = setup.weight_alias(key)
        planned = self.plan(alias)
        if not planned["supported"]:
            raise ValueError("Use an existing llama-server for this platform.")
        with self._setup_lock:
            if self.setup_status["state"] in {"downloading", "verifying", "configuring"}:
                return {"started": False}
            model = self._get_settings().model
            baseline = model.server_config()
            runtime = setup.available_runtime(self._folder, model.llama_server)
            weight = setup.WEIGHTS[alias]
            entry = next(m for m in CATALOG if m.alias == alias)
            found = find_file(entry, model_folders(model, self._folder))
            target = found or self._folder / "models" / weight.local
            hw = detect()
            chat_memory = context if context in CONTEXTS else 16384
            runtimes = [
                (spec, self._folder / "runtime" / spec.local)
                for spec in runtimes_to_fetch(self._folder, runtime is not None)
            ]
            files = [*runtimes, *([] if found else [(weight, target)])]
            family = entry.family

            def status(state: str, **details: Any) -> None:
                self.setup_status = {"state": state, "alias": alias, "family": family, **details}
                self._emit("model.setup_changed", self.setup_status)

            shown: tuple[str, int] | None = None
            last_update = 0.0

            def progress(spec: FileSpec, done: int, total: int) -> None:
                nonlocal shown, last_update
                progress_key = (spec.local, done * 100 // total)
                now = time.monotonic()
                if progress_key != shown or now - last_update >= 1:
                    shown, last_update = progress_key, now
                    status("downloading", file=spec.local, done=done, total=total)

            def verifying(spec: FileSpec) -> None:
                status("verifying", file=spec.local)

            def success() -> None:
                status("configuring")
                binary = runtime
                for spec, archive in runtimes:
                    gpu = spec is setup.RUNTIME_VULKAN
                    dest = (setup.vulkan_folder if gpu else setup.runtime_folder)(self._folder)
                    installed = setup.install_runtime(archive, dest)
                    archive.unlink(missing_ok=True)
                    binary = binary if gpu else installed
                if binary is None:
                    raise ValueError("The llama.cpp runtime is missing. Run setup again.")
                chosen = self._sized_settings(entry, target, chat_memory, hw, binary)
                with self._settings_lock:
                    if self._closing.is_set():
                        return
                    if self._get_settings().model.server_config() != baseline:
                        raise ValueError(
                            "Model settings changed during setup. Select the saved files."
                        )
                    data = self._get_settings().to_dict()
                    data["model"].update(chosen)
                    data["cloud"]["provider"] = ""
                    self._apply_settings(Settings.from_dict(data))
                self._audit.write("inference_setup_finished", model=alias)
                status("configured")
                with contextlib.suppress(ValueError):
                    self._on_setup_measure()

            def failed(error: str) -> None:
                status("paused" if error == PAUSED else "error", detail=error)

            status("downloading")
            if not self._downloads.start_many(
                files, progress, success, failed, on_verify=verifying
            ):
                status("error", detail="Another download is in progress.")
                return {"started": False}
            self._audit.write(
                "inference_setup_started", sources=[s.url for s, _ in files], by="user"
            )
            return {"started": True}

    def performance(self) -> dict[str, Any]:
        m = self._get_settings().model
        stored = benchmark.load(self._folder / "performance.json")
        gpu_runtime = setup.available_vulkan(self._folder)
        current = benchmark.fingerprint(detect(), m, gpu_runtime)
        return {
            "measured": stored or None,
            "stale": bool(stored) and stored.get("fingerprint") != current,
            "status": self.measure_status,
            "can_measure": not m.external_url and Path(m.gguf_path).is_file(),
            "gpu_runtime": gpu_runtime is not None or not setup.supported(),
            "gpu_runtime_bytes": setup.RUNTIME_VULKAN.size,
            "min_generate": benchmark.MIN_GENERATE,
        }

    def _measure_set(self, state: str, **details: Any) -> None:
        self.measure_status = {"state": state, **details}
        self._emit("model.measure_changed", self.measure_status)

    def start_measure(self, by: str = "user") -> dict[str, Any]:
        with self._measure_lock:
            if self.measure_status["state"] == "measuring":
                return {"started": False}
            settings = self._get_settings()
            m = settings.model
            if settings.cloud.provider:
                raise ValueError(
                    "The speed test is for the model on this computer. Switch to it first."
                )
            if m.external_url:
                raise ValueError("SPA measures only the model server it starts itself.")
            if not m.gguf_path or not Path(m.gguf_path).is_file():
                raise ValueError("Set up a model first.")
            if self._agent_busy():
                raise ValueError("Wait until the current task has finished.")
            self._measure_cancel.clear()
            self._measure_set("measuring", step="Looking at this computer")
        self._audit.write("speed_test_started", by=by)
        threading.Thread(target=self.run_measure, args=(m,), daemon=True).start()
        return {"started": True}

    def cancel_measure(self) -> None:
        self._measure_cancel.set()

    def run_measure(self, m: ModelSettings) -> None:
        stop = lambda: self._measure_cancel.is_set() or self._closing.is_set()  # noqa: E731
        stopped_model = False
        try:
            self._model.stop("measuring", "Paused while SPA measures its speed")
            stopped_model = True
            hw = detect()
            found = benchmark.candidates(m, self._folder, hw)
            if not found:
                self._measure_set("error", detail="No llama-server was found to measure with.")
                return
            results: list[benchmark.Result] = []
            for index, candidate in enumerate(found):
                if stop():
                    break
                self._measure_set("measuring", step=candidate.label, index=index, total=len(found))
                log = self._folder / "speed-test.log"
                results.append(benchmark.measure(candidate, log, cancelled=stop))
            if stop():
                self._audit.write("speed_test_finished", outcome="skipped")
                self._measure_set("skipped")
                return
            chosen = benchmark.best(results)
            record = {
                "fingerprint": benchmark.fingerprint(hw, m, setup.available_vulkan(self._folder)),
                "measured": time.strftime("%Y-%m-%d %H:%M"),
                "model": Path(m.gguf_path).name,
                "context": m.context,
                "chosen": chosen.label if chosen else "",
                "results": [asdict(r) for r in results],
            }
            benchmark.save(self._folder / "performance.json", record)
            with self._settings_lock:
                settings = self._get_settings()
                if chosen and settings.model.server_config() == m.server_config():
                    data = settings.to_dict()
                    data["model"].update(benchmark.settings_for(chosen, self._folder))
                    new = Settings.from_dict(data)
                    if new.model.server_config() != settings.model.server_config():
                        self._apply_settings(new)
            self._audit.write("speed_test_finished", outcome="done", chosen=record["chosen"])
            self._measure_set("done", chosen=record["chosen"])
        except (OSError, ValueError, RuntimeError) as exc:
            self._measure_set("error", detail=str(exc))
        finally:
            settings = self._get_settings()
            if (
                stopped_model
                and not self._closing.is_set()
                and self._model.status["state"] == "measuring"
                and not settings.cloud.provider
            ):
                self._model.start(settings.model)

    def fetch_gpu_runtime(self) -> dict[str, Any]:
        if not setup.supported() or setup.available_vulkan(self._folder) is not None:
            return {"started": False}
        spec = setup.RUNTIME_VULKAN
        archive = self._folder / "runtime" / spec.local
        shown = {"pct": -1}

        def progress(done: int, total: int) -> None:
            pct = done * 100 // max(total, 1)
            if pct != shown["pct"]:
                shown["pct"] = pct
                self._emit(
                    "runtime.download", {"state": "downloading", "done": done, "total": total}
                )

        def done(path: Path) -> None:
            setup.install_runtime(path, setup.vulkan_folder(self._folder))
            path.unlink(missing_ok=True)
            self._audit.write("download_finished", file=spec.local, ok=True)
            self._emit("runtime.download", {"state": "done"})

        def failed(error: str) -> None:
            self._audit.write("download_finished", file=spec.local, ok=False, error=error)
            self._emit("runtime.download", {"state": "failed", "error": error})

        started = self._downloads.start(spec, archive, progress, done, failed)
        if started:
            self._audit.write("download_started", file=spec.local, source=spec.url, by="user")
        return {"started": started}
