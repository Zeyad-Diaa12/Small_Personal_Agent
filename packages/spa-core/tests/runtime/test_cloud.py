"""Cloud models (ADR-0043): keys, status, the audited backend and its errors, all against a
local fake of OpenRouter. No test reaches a real provider."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from spa_core.config.settings import CloudSettings
from spa_core.runtime.cloud import OPENROUTER_KEY, CloudModels
from spa_core.storage.audit import AuditLog
from spa_core.storage.secrets import SecretStore
from spa_model import BackendError, GenerationConfig, Message

REPLY = {"choices": [{"message": {"content": "hello from the cloud"}}],
         "usage": {"prompt_tokens": 30, "completion_tokens": 4}}  # fmt: skip
MODELS = {"data": [
    {"id": "b/vision", "name": "B Vision", "context_length": 200000,
     "architecture": {"input_modalities": ["text", "image"]},
     "supported_parameters": ["tools", "temperature"], "pricing": {"prompt": "0.000002"}},
    {"id": "a/text", "name": "A Text", "context_length": 64000,
     "architecture": {"input_modalities": ["text"]},
     "supported_parameters": ["tools"], "pricing": {"prompt": "0"}},
    {"id": "c/no-tools", "name": "C", "context_length": 8000,
     "architecture": {"input_modalities": ["text"]}, "supported_parameters": ["temperature"]},
]}  # fmt: skip


class FakeRouter:
    def __init__(self) -> None:
        self.url = ""
        self.status = 200
        self.body: Any = REPLY
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []


@pytest.fixture
def router() -> Iterator[FakeRouter]:
    state = FakeRouter()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            state.headers.append(dict(self.headers))
            self._send(200, MODELS)

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            state.requests.append(json.loads(raw))
            state.headers.append(dict(self.headers))
            self._send(state.status, state.body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_address[1]}/api/v1"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def cloud(router: FakeRouter, tmp_path: Path) -> tuple[CloudModels, SecretStore, AuditLog]:
    secrets = SecretStore()
    audit = AuditLog(tmp_path / "audit.jsonl")
    audit.mask = secrets.mask
    return CloudModels(secrets, audit, openrouter_url=router.url), secrets, audit


OPENROUTER = CloudSettings(provider="openrouter", openrouter_model="a/text")


def test_the_key_lives_in_the_secret_store_and_never_in_status(router, tmp_path) -> None:
    models, secrets, _ = cloud(router, tmp_path)
    assert not models.configured("openrouter")
    assert models.model_status(OPENROUTER)["state"] == "missing"
    assert models.backend(OPENROUTER) is None
    models.set_key("openrouter", "  sk-or-secret-value  ")
    assert secrets.get(OPENROUTER_KEY) == "sk-or-secret-value"
    status = models.status(OPENROUTER)
    assert status["openrouter"]["has_key"] is True
    assert "sk-or-secret-value" not in json.dumps(status)
    ready = models.model_status(OPENROUTER)
    assert ready["state"] == "ready" and ready["label"] == "Cloud · OpenRouter · a/text"
    for bad in ("", "two\nlines", "x" * 600):
        with pytest.raises(ValueError):
            models.set_key("openrouter", bad)
    models.delete_key("openrouter")
    assert not models.configured("openrouter")


def test_calls_carry_the_key_and_the_no_retention_rule_and_are_audited(router, tmp_path) -> None:
    models, _, _ = cloud(router, tmp_path)
    models.set_key("openrouter", "sk-or-secret-value")
    backend = models.backend(OPENROUTER)
    assert backend is not None and not hasattr(backend, "count_tokens")
    out = backend.generate([Message("user", "my private note")], [], GenerationConfig())
    assert out.text == "hello from the cloud"
    assert router.headers[-1]["Authorization"] == "Bearer sk-or-secret-value"
    assert "HTTP-Referer" not in router.headers[-1] and "X-Title" not in router.headers[-1]
    assert router.requests[-1]["provider"] == {"zdr": True}
    off = CloudSettings(provider="openrouter", openrouter_model="a/text", zdr=False)
    models.backend(off).generate([Message("user", "x")], [], GenerationConfig())  # type: ignore[union-attr]
    assert "provider" not in router.requests[-1]
    log = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    entry = json.loads(log.splitlines()[0])
    assert entry["kind"] == "model_call" and entry["provider"] == "openrouter"
    assert entry["model"] == "a/text" and entry["prompt_tokens"] == 30
    assert "my private note" not in log and "sk-or-secret-value" not in log


@pytest.mark.parametrize(
    ("status", "words"),
    [(401, "key"), (402, "credits"), (429, "too many"), (503, "keep no data")],
)
def test_provider_errors_read_as_plain_sentences(router, tmp_path, status, words) -> None:
    models, _, _ = cloud(router, tmp_path)
    models.set_key("openrouter", "sk-or-secret-value")
    router.status, router.body = status, {"error": {"code": status, "message": "nope"}}
    with pytest.raises(BackendError, match=words) as caught:
        models.backend(OPENROUTER).generate([Message("user", "x")], [], GenerationConfig())  # type: ignore[union-attr]
    assert "sk-or-secret-value" not in str(caught.value)
    assert "Settings > Model" in str(caught.value)


def test_the_model_list_offers_models_that_take_tools(router, tmp_path) -> None:
    models, _, _ = cloud(router, tmp_path)
    rows = models.models("openrouter")
    assert [r["id"] for r in rows] == ["a/text", "b/vision"]
    vision = rows[1]
    assert vision["context"] == 200000 and vision["images"] is True and vision["name"] == "B Vision"
    assert rows[0]["free"] is True and vision["free"] is False


def test_chatgpt_is_not_ready_until_signed_in(router, tmp_path) -> None:
    models, _, _ = cloud(router, tmp_path)
    plan = CloudSettings(provider="chatgpt", chatgpt_model="gpt-x")
    status = models.model_status(plan)
    assert status["state"] == "missing" and "Sign in" in status["detail"]
    assert models.backend(plan) is None
    assert models.status(plan)["chatgpt"]["usage_page"] == "https://chatgpt.com/settings/usage"
