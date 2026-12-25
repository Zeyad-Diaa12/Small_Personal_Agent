"""JSON-RPC handlers for local models, downloads, vision, speed tests, and cloud models."""

from __future__ import annotations

from typing import Any, Protocol

from spa_core.api.routers.common import checked
from spa_core.api.server import EventServer


class ModelApi(Protocol):
    def restart_model(self) -> None: ...
    def cloud_status(self) -> dict[str, Any]: ...
    def cloud_set_key(self, provider: str, value: str) -> None: ...
    def cloud_delete_key(self, provider: str) -> None: ...
    def cloud_models(self, provider: str) -> dict[str, Any]: ...
    def cloud_sign_in(self) -> dict[str, Any]: ...
    def cloud_sign_out(self) -> dict[str, Any]: ...
    def vision_status(self) -> dict[str, Any]: ...
    def inference_setup(self, key: str) -> dict[str, Any]: ...
    def start_inference_setup(self, key: str, context: int | None = None) -> dict[str, Any]: ...
    def model_catalog(self) -> dict[str, Any]: ...
    def use_model(self, key: str, context: int | None = None) -> dict[str, Any]: ...
    def set_vision(self, alias: str, on: bool) -> dict[str, Any]: ...
    def cancel_download(self) -> None: ...
    def delete_model(self, alias: str) -> dict[str, Any]: ...
    def download_projector(self, alias: str) -> dict[str, Any]: ...
    def performance(self) -> dict[str, Any]: ...
    def start_measure(self, by: str = "user") -> dict[str, Any]: ...
    def cancel_measure(self) -> None: ...
    def fetch_gpu_runtime(self) -> dict[str, Any]: ...
    def warm_model(self) -> dict[str, Any]: ...


def _model_key(params: dict[str, Any]) -> str:
    return str(params.get("model") or params.get("family") or "qwen")


def _context(params: dict[str, Any]) -> int | None:
    value = params.get("context")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def register(server: EventServer, app: ModelApi) -> None:
    h = server.handle
    h("model.restart", lambda p: app.restart_model())
    h("model.warm", lambda p: app.warm_model())  # returns at once; warming runs in the back
    h("cloud.status", lambda p: app.cloud_status())
    h(
        "cloud.set_key",
        lambda p: checked(lambda: app.cloud_set_key(str(p["provider"]), str(p["value"]))),
    )
    h("cloud.delete_key", lambda p: checked(lambda: app.cloud_delete_key(str(p["provider"]))))
    h("cloud.models", lambda p: checked(lambda: app.cloud_models(str(p["provider"]))))
    h("cloud.sign_in", lambda p: checked(app.cloud_sign_in))
    h("cloud.sign_out", lambda p: checked(app.cloud_sign_out))
    h("model.vision", lambda p: app.vision_status())
    h("model.setup", lambda p: checked(lambda: app.inference_setup(_model_key(p))))
    h("model.setup_start", lambda p: checked(lambda: app.start_inference_setup(_model_key(p))))
    h("model.catalog", lambda p: app.model_catalog())
    h("model.use", lambda p: checked(lambda: app.use_model(_model_key(p), _context(p))))
    h(
        "model.set_vision",
        lambda p: checked(lambda: app.set_vision(str(p["alias"]), p.get("on") is True)),
    )
    h("model.download_cancel", lambda p: app.cancel_download())
    h("model.delete", lambda p: checked(lambda: app.delete_model(str(p["model"]))))
    h("model.download_projector", lambda p: app.download_projector(str(p["alias"])))
    h("model.performance", lambda p: app.performance())
    h("model.measure", lambda p: checked(app.start_measure))
    h("model.measure_cancel", lambda p: app.cancel_measure())
    h("model.fetch_gpu_runtime", lambda p: app.fetch_gpu_runtime())
