"""Model selection, vision toggle, and cloud provider service (ADR-0030, ADR-0033, ADR-0043)."""

from __future__ import annotations

import dataclasses
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from spa_model import BackendError

from spa_core.config import Settings
from spa_core.runtime import setup
from spa_core.runtime.chatgpt_auth import SignInFailed
from spa_core.runtime.cloud import CloudModels
from spa_core.runtime.downloads import Downloads, FileSpec
from spa_core.runtime.hardware import Hardware, detect
from spa_core.runtime.llama import LlamaServer
from spa_core.runtime.profiles import (
    CATALOG,
    CONTEXTS,
    PROJECTORS,
    Model,
    catalog,
    find_file,
    model_folders,
    next_local_model,
    setup_for,
    vision_report,
)
from spa_core.storage.audit import AuditLog
from spa_core.storage.secrets import SecretStore


def name_known_model(settings: Settings) -> None:
    """Give a known GGUF file its catalog alias so its vision projector resolves cleanly."""
    known = Path(settings.model.gguf_path).name.lower()
    match = next((m for m in CATALOG if m.file.lower() == known), None)
    if match is not None:
        settings.model.alias = match.alias


def runtimes_to_fetch(folder: Path, have_cpu: bool) -> list[FileSpec]:
    """Pinned llama.cpp builds first-run setup still needs (CPU and Vulkan)."""
    if not setup.supported():
        return []
    needed = [] if have_cpu else [setup.RUNTIME]
    if setup.available_vulkan(folder) is None:
        needed.append(setup.RUNTIME_VULKAN)
    return needed


class ModelService:
    """Owns local/cloud backend selection, catalog switching, vision, and cloud auth."""

    def __init__(
        self,
        folder: Path,
        get_model: Callable[[], LlamaServer],
        get_cloud: Callable[[], CloudModels],
        downloads: Downloads,
        get_secrets: Callable[[], SecretStore],
        *,
        get_settings: Callable[[], Settings],
        apply_settings: Callable[[Settings], None],
        settings_lock: threading.RLock,
        audit: AuditLog,
        emit: Callable[[str, dict[str, Any]], None],
        agent_busy: Callable[[], bool],
        get_setup_status: Callable[[], dict[str, Any]],
        is_measuring: Callable[[], bool],
        start_setup: Callable[[str, int | None], dict[str, Any]],
    ) -> None:
        self._folder = folder
        self._get_model = get_model
        self._get_cloud = get_cloud
        self._downloads = downloads
        self._get_secrets = get_secrets
        self._get_settings = get_settings
        self._apply_settings = apply_settings
        self._settings_lock = settings_lock
        self._audit = audit
        self._emit = emit
        self._agent_busy = agent_busy
        self._get_setup_status = get_setup_status
        self._is_measuring = is_measuring
        self._start_setup = start_setup
        self._cloud_signing = threading.Lock()

    def backend(self) -> Any:
        settings = self._get_settings()
        if settings.cloud.provider:
            return self._get_cloud().backend(settings.cloud)
        return self._get_model().backend

    def status(self) -> dict[str, Any]:
        settings = self._get_settings()
        if settings.cloud.provider:
            return self._get_cloud().model_status(settings.cloud)
        return dict(self._get_model().status)

    def on_llama_status(self, status: dict[str, Any]) -> None:
        if not self._get_settings().cloud.provider:
            self._emit("model.status", status)

    def switch_model(self, old: Settings, new: Settings) -> None:
        """Start, stop, or keep llama-server after settings change."""
        if new.cloud.provider:
            if not old.cloud.provider:
                self._get_model().stop()
            if new.cloud != old.cloud:
                c = new.cloud
                self._audit.write(
                    "cloud_model_chosen",
                    provider=c.provider,
                    model=c.model_name(),
                    images=bool(c.images.get(c.provider)),
                    by="user",
                )
                self._emit("model.status", self.status())
            return
        if old.cloud.provider:
            self._audit.write("cloud_model_off", provider=old.cloud.provider, by="user")
            self._get_model().start(new.model)
        elif new.model.server_config() != old.model.server_config():
            self._get_model().start(new.model)

    def restart(self) -> None:
        settings = self._get_settings()
        if not settings.cloud.provider:
            self._get_model().start(settings.model)

    def available_step_up(self) -> str | None:
        """Next higher-rank local catalog model installed on disk and fitting hardware, or None
        (ADR-0056 Rung 2, ADR-0072). Strictly local-to-local; never downloads or uses cloud."""
        settings = self._get_settings()
        if settings.cloud.provider or settings.model.external_url:
            return None
        if setup.available_runtime(self._folder, settings.model.llama_server) is None:
            return None
        nxt = next_local_model(settings.model, detect(), self._folder)
        return nxt[0].alias if nxt is not None else None

    def step_up_local(
        self, target_alias: str, *, cancelled: Callable[[], bool] | None = None
    ) -> Any | None:
        """Temporarily load a higher local catalog model for Rung 2 without changing saved
        settings (ADR-0056, ADR-0072). Returns the ready backend, or None on any refusal/failure."""
        settings = self._get_settings()
        if settings.cloud.provider or settings.model.external_url:
            return None
        entry = next((m for m in CATALOG if m.alias == target_alias), None)
        if entry is None:
            return None
        current = settings.model
        path = find_file(entry, model_folders(current, self._folder))
        if path is None or setup.available_runtime(self._folder, current.llama_server) is None:
            return None
        sized = self.sized_settings(entry, path, current.context or 16384, detect())
        stepped = dataclasses.replace(
            current,
            alias=sized["alias"],
            gguf_path=sized["gguf_path"],
            llama_server=sized["llama_server"],
            device=sized["device"],
            gpu_layers=sized["gpu_layers"],
            cache_type=sized["cache_type"],
            context=sized["context"],
            threads=sized["threads"],
            external_url="",
        )
        llama = self._get_model()
        self._audit.write(
            "model_step_up",
            from_model=current.alias,
            to_model=entry.alias,
            by="effort_ladder",
        )
        llama.start(stepped)
        if llama.ensure_warm(cancelled=cancelled) and llama.backend is not None:
            return llama.backend
        llama.start(current)
        return None

    def restore_configured_local(self) -> None:
        """Return llama-server to the user's configured local model after a Rung 2 step-up."""
        settings = self._get_settings()
        if settings.cloud.provider or settings.model.external_url or not settings.model.gguf_path:
            return
        llama = self._get_model()
        if llama.status.get("alias") != settings.model.alias:
            llama.start(settings.model)

    def sized_settings(
        self, entry: Model, path: Path, context: int, hw: Hardware, runtime: Path | None = None
    ) -> dict[str, Any]:
        current = self._get_settings().model
        if runtime is not None:
            current = dataclasses.replace(current, llama_server=str(runtime))
        sized = setup_for(entry, path, context, hw, current, self._folder)
        return {
            "alias": entry.alias,
            "gguf_path": str(path),
            "llama_server": sized.llama_server,
            "device": sized.device,
            "gpu_layers": sized.gpu_layers,
            "cache_type": sized.cache_type,
            "context": context,
            "threads": sized.threads or hw.threads_for_model,
            "external_url": "",
        }

    def catalog(self) -> dict[str, Any]:
        hw = detect()
        settings = self._get_settings()
        runtime = setup.available_runtime(self._folder, settings.model.llama_server)
        return {
            "models": catalog(hw, settings.model, self._folder),
            "extra_bytes": sum(
                s.size for s in runtimes_to_fetch(self._folder, runtime is not None)
            ),
            "runtime_missing": runtime is None,
            "contexts": list(CONTEXTS),
            "hardware": {**asdict(hw), "tier": hw.tier},
            "gpu_runtime": (
                setup.available_vulkan(self._folder) is not None or not setup.supported()
            ),
            "gpu_runtime_bytes": setup.RUNTIME_VULKAN.size,
            "setup": self._get_setup_status(),
            "step_up": self.available_step_up(),  # the model SPA loads for a harder step
        }

    def use_model(self, key: str, context: int | None = None) -> dict[str, Any]:
        alias = setup.weight_alias(key)
        entry = next(m for m in CATALOG if m.alias == alias)
        current = self._get_settings().model
        same = Path(current.gguf_path).name.lower() == entry.file.lower()
        chat_memory = context if context in CONTEXTS else (current.context if same else 16384)
        if self._agent_busy():
            raise ValueError("Wait until the current task has finished.")
        if self._is_measuring():
            raise ValueError("Wait until the speed test has finished, or skip it.")
        path = find_file(entry, model_folders(current, self._folder))
        if path is None or setup.available_runtime(self._folder, current.llama_server) is None:
            return {"downloading": True, **self._start_setup(alias, chat_memory)}
        chosen = self.sized_settings(entry, path, chat_memory, detect())
        with self._settings_lock:
            data = self._get_settings().to_dict()
            data["model"].update(chosen)
            data["cloud"]["provider"] = ""
            self._apply_settings(Settings.from_dict(data))
        self._audit.write("model_chosen", model=alias, context=chat_memory, by="user")
        return {"downloading": False, "started": True}

    def set_vision(self, alias: str, on: bool) -> dict[str, Any]:
        settings = self._get_settings()
        row = next(
            (r for r in vision_report(settings.model, None) if r["alias"] == alias),
            None,
        )
        if row is None:
            raise ValueError("SPA does not know this model.")
        if on and not row["have"]:
            raise ValueError("Download the vision file first.")
        with self._settings_lock:
            data = self._get_settings().to_dict()
            model = data["model"]
            model["vision"] = {**model["vision"], alias: on}
            if on and not model["projectors"].get(alias):
                model["projectors"] = {**model["projectors"], alias: row["path"]}
            self._apply_settings(Settings.from_dict(data))
        return {"on": on}

    def vision_status(self) -> dict[str, Any]:
        settings = self._get_settings()
        return {
            "ready": settings.model.sees_images(),
            "models": vision_report(settings.model, detect()),
            "download": self._downloads.current(),
        }

    def download_projector(self, alias: str) -> dict[str, Any]:
        spec = PROJECTORS.get(alias)
        folder = self._get_settings().model.model_folder()
        if spec is None or folder is None:
            raise ValueError("SPA knows no vision projector for this model, or its folder.")
        shown = {"pct": -1}

        def progress(done: int, total: int) -> None:
            pct = done * 100 // max(total, 1)
            if pct != shown["pct"]:
                shown["pct"] = pct
                self._emit(
                    "download.progress",
                    {"alias": alias, "file": spec.local, "done": done, "total": total},
                )

        def done(path: Path) -> None:
            self._audit.write("download_finished", file=spec.local, ok=True)
            with self._settings_lock:
                data = self._get_settings().to_dict()
                projectors = {**data["model"]["projectors"], alias: str(path)}
                data["model"] = {**data["model"], "projectors": projectors}
                self._apply_settings(Settings.from_dict(data))
            self._emit("download.finished", {"alias": alias, "file": spec.local, "path": str(path)})

        def failed(error: str) -> None:
            self._audit.write("download_finished", file=spec.local, ok=False, error=error)
            self._emit("download.failed", {"alias": alias, "file": spec.local, "error": error})

        path = self._folder / "models" / "projectors" / spec.local
        started = self._downloads.start(spec, path, progress, done, failed)
        if started:
            self._audit.write("download_started", file=spec.local, source=spec.url, by="user")
        return {"started": started}

    # ---- cloud models (ADR-0043) ------------------------------------------------------------
    def cloud_status(self) -> dict[str, Any]:
        return self._get_cloud().status(self._get_settings().cloud)

    def _cloud_changed(self) -> None:
        self._emit("cloud.changed", self.cloud_status())
        self._emit("model.status", self.status())

    def cloud_set_key(self, provider: str, value: str) -> None:
        self._get_cloud().set_key(provider, value)
        self._audit.write("cloud_key_saved", provider=provider, by="user")
        self._cloud_changed()

    def cloud_delete_key(self, provider: str) -> None:
        self._get_cloud().delete_key(provider)
        self._audit.write("cloud_key_removed", provider=provider, by="user")
        self._cloud_changed()

    def cloud_models(self, provider: str) -> dict[str, Any]:
        try:
            models = self._get_cloud().models(provider)
        except BackendError as exc:
            raise ValueError(self._get_secrets().mask(str(exc))[:300]) from exc
        return {"models": models}

    def cloud_sign_in(self) -> dict[str, Any]:
        if not self._cloud_signing.acquire(blocking=False):
            return {"started": False}
        self._audit.write("cloud_sign_in_started", provider="chatgpt", by="user")

        def run() -> None:
            try:
                self._emit("cloud.sign_in", {"state": "waiting"})
                account = self._get_cloud().auth.sign_in(webbrowser.open)
            except (SignInFailed, BackendError) as exc:
                detail = self._get_secrets().mask(str(exc))[:300]
                self._audit.write("cloud_sign_in_failed", provider="chatgpt", error=detail)
                self._emit("cloud.sign_in", {"state": "failed", "detail": detail})
                return
            finally:
                self._cloud_signing.release()
            self._audit.write("cloud_signed_in", provider="chatgpt")
            self._emit("cloud.sign_in", {"state": "done", "account": account})
            self._cloud_changed()

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def cloud_sign_out(self) -> dict[str, Any]:
        revoked = self._get_cloud().auth.sign_out()
        self._audit.write("cloud_signed_out", provider="chatgpt", revoked=revoked, by="user")
        self._cloud_changed()
        return {"revoked": revoked}
