"""Cloud models the user chose: OpenRouter and the ChatGPT plan (ADR-0043).

This module holds the provider keys (in the secret store), builds the backend for the chosen
model, writes one audit entry per call (provider, model, token counts; never content) and
turns provider errors into sentences the chat can show. It never falls back on its own: an
error says what happened and points to Settings > Model.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any

from spa_model import (
    BackendError,
    BackendInfo,
    GenerationConfig,
    Message,
    ModelBackend,
    ModelResponse,
    OpenAICompatBackend,
    ResponsesBackend,
    ResponsesError,
    Stopped,
    ToolSpec,
)
from spa_model.responses import OPENAI_API

from spa_core.config.settings import CLOUD_PROVIDERS, CloudSettings
from spa_core.runtime.chatgpt_auth import USAGE_PAGE, ChatGPTAuth, SignInNeeded
from spa_core.storage.audit import AuditLog
from spa_core.storage.secrets import SecretStore

OPENROUTER_API = "https://openrouter.ai/api/v1"
OPENROUTER_KEY = "model/openrouter/api_key"
MAX_KEY = 512
BACK_HOME = "You can switch to the model on this computer in Settings > Model."
# ChatGPT plan errors (OpenAI's errors page) in the user's words.
PLAN_ERRORS = {
    "subscription_sharing_usage_limit_exceeded":
        f"Your ChatGPT plan's usage limit is reached. See {USAGE_PAGE}.",
    "subscription_sharing_user_not_eligible":
        "This ChatGPT account cannot use its plan in other apps.",
    "subscription_sharing_invalid_user": "ChatGPT no longer accepts this sign-in. Sign in again.",
    "subscription_sharing_usage_unavailable": "ChatGPT cannot serve the plan now. Try again soon.",
    "subscription_sharing_user_unavailable": "ChatGPT cannot serve the plan now. Try again soon.",
}  # fmt: skip


class CloudModels:
    def __init__(
        self,
        store: SecretStore,
        audit: AuditLog,
        *,
        openrouter_url: str = OPENROUTER_API,
        chatgpt_url: str = OPENAI_API,
        auth: ChatGPTAuth | None = None,
    ) -> None:
        self._store = store
        self._audit = audit
        self._openrouter_url = openrouter_url
        self._chatgpt_url = chatgpt_url
        self.auth = auth or ChatGPTAuth(store)
        self._lock = threading.Lock()
        self._cached: tuple[tuple[Any, ...], ModelBackend] | None = None

    # ---- what is set up ---------------------------------------------------------------------
    def configured(self, provider: str) -> bool:
        if provider == "openrouter":
            return bool(self._store.get(OPENROUTER_KEY))
        return provider == "chatgpt" and self.auth.signed_in()

    def status(self, cloud: CloudSettings) -> dict[str, Any]:
        """For the Model page: what is set up. Never a key or token."""
        return {
            "provider": cloud.provider,
            "label": cloud.label() if cloud.provider else "",
            "openrouter": {"has_key": self.configured("openrouter")},
            "chatgpt": {
                "signed_in": self.configured("chatgpt"),
                "account": self.auth.account(),
                "usage_page": USAGE_PAGE,
            },
        }

    def model_status(self, cloud: CloudSettings) -> dict[str, Any]:
        """The ``model.status`` the companion shows while a cloud model is chosen."""
        name = CLOUD_PROVIDERS[cloud.provider]
        base = {"cloud": name, "label": cloud.label(), "alias": cloud.model_name() or None}
        if not self.configured(cloud.provider):
            detail = ("Add your OpenRouter key in Settings > Model." if cloud.provider ==
                      "openrouter" else "Sign in with ChatGPT in Settings > Model.")  # fmt: skip
            return {**base, "state": "missing", "detail": detail}
        if not cloud.model_name():
            return {**base, "state": "missing", "detail": f"Choose a {name} model."}
        return {**base, "state": "ready", "detail": ""}

    def set_key(self, provider: str, value: str) -> None:
        if provider != "openrouter":
            raise ValueError("Only OpenRouter uses a key; ChatGPT uses Sign in.")
        key = value.strip()
        if not key or len(key) > MAX_KEY or any(c in key for c in "\r\n\t "):
            raise ValueError("Paste the OpenRouter key as one line.")
        self._store.set(OPENROUTER_KEY, key)
        self._forget()

    def delete_key(self, provider: str) -> None:
        if provider == "openrouter":
            self._store.delete(OPENROUTER_KEY)
            self._forget()

    def _forget(self) -> None:
        with self._lock:
            self._cached = None

    # ---- models -------------------------------------------------------------------------------
    def models(self, provider: str) -> list[dict[str, Any]]:
        """The models the user can choose from, asked for when they press the button."""
        if provider == "chatgpt":
            if not self.configured("chatgpt"):
                raise ValueError("Sign in with ChatGPT first.")
            plan = ResponsesBackend("", self.auth.access_token, base_url=self._chatgpt_url)
            return plan.list_models()
        if provider != "openrouter":
            raise ValueError("Unknown provider.")
        return self._openrouter_models()

    def _openrouter_models(self) -> list[dict[str, Any]]:
        headers = {"Accept": "application/json"}
        if key := self._store.get(OPENROUTER_KEY):
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(  # noqa: S310 - fixed https address (tests: loopback)
            f"{self._openrouter_url}/models?supported_parameters=tools", headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:  # noqa: S310
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ValueError(f"OpenRouter's model list did not load: {type(exc).__name__}") from exc
        rows = body.get("data") if isinstance(body, dict) else None
        out = []
        for m in rows if isinstance(rows, list) else []:
            if not isinstance(m, dict) or "tools" not in (m.get("supported_parameters") or []):
                continue
            inputs = (m.get("architecture") or {}).get("input_modalities") or []
            price = str((m.get("pricing") or {}).get("prompt") or "")
            out.append({
                "id": str(m.get("id")), "name": str(m.get("name") or m.get("id")),
                "context": int(m.get("context_length") or 0), "images": "image" in inputs,
                "free": price == "0",
            })  # fmt: skip
        return sorted(out, key=lambda r: r["name"].lower())

    # ---- the backend ----------------------------------------------------------------------------
    def backend(self, cloud: CloudSettings) -> ModelBackend | None:
        """The chosen cloud model, or None while it is not set up."""
        provider, model = cloud.provider, cloud.model_name()
        if not provider or not model or not self.configured(provider):
            return None
        key = (provider, model, cloud.zdr, self._store.get(OPENROUTER_KEY))
        with self._lock:
            if self._cached and self._cached[0] == key:
                return self._cached[1]
            inner: ModelBackend
            if provider == "openrouter":
                rules = {"provider": {"zdr": True}} if cloud.zdr else None
                inner = OpenAICompatBackend(
                    model, self._openrouter_url, api_key=key[3], allow_remote=True,
                    engine="openrouter", extra_body=rules,
                )  # fmt: skip
            else:
                inner = ResponsesBackend(model, self.auth.access_token, base_url=self._chatgpt_url)
            backend = _Audited(inner, provider, model, self._audit, cloud.zdr)
            self._cached = (key, backend)
            return backend


class _Audited:
    """A cloud backend that writes one audit entry per call and says errors plainly. It has
    no ``count_tokens``: SPA estimates the prompt size instead of sending it twice."""

    def __init__(
        self, inner: ModelBackend, provider: str, model: str, audit: AuditLog, zdr: bool
    ) -> None:
        self._inner = inner
        self._provider = provider
        self._model = model
        self._audit = audit
        self._zdr = zdr

    def info(self) -> BackendInfo:
        return self._inner.info()

    def abort(self) -> None:
        """Stop: end the call in flight now, not when the provider finishes."""
        abort = getattr(self._inner, "abort", None)
        if callable(abort):
            abort()

    def generate(
        self, messages: Sequence[Message], tools: Sequence[ToolSpec], config: GenerationConfig
    ) -> ModelResponse:
        try:
            response = self._inner.generate(messages, tools, config)
        except Stopped:
            self._audit.write("model_call_stopped", provider=self._provider, model=self._model)
            raise
        except BackendError as exc:
            text = self._words(exc)
            self._audit.write("model_call_failed", provider=self._provider, model=self._model,
                              error=str(exc)[:300])  # fmt: skip
            raise BackendError(text) from exc
        self._audit.write(
            "model_call", provider=self._provider, model=self._model,
            prompt_tokens=response.usage.prompt_tokens,
            completion_tokens=response.usage.completion_tokens,
        )  # fmt: skip
        return response

    def _words(self, exc: BackendError) -> str:
        name = CLOUD_PROVIDERS[self._provider]
        if isinstance(exc, SignInNeeded):
            return str(exc)
        if isinstance(exc, ResponsesError):
            said = PLAN_ERRORS.get(exc.code or "")
            if said:
                return f"{said} {BACK_HOME}"
            return f"ChatGPT did not answer ({exc.code or exc.status or 'error'}). {BACK_HOME}"
        status = re.match(r"HTTP (\d{3})", str(exc))
        code = int(status.group(1)) if status else 0
        if code == 401:
            said = "OpenRouter refused the key. Check it in Settings > Model."
        elif code == 402:
            said = "Your OpenRouter account has no credits left. Add credits on openrouter.ai."
        elif code == 429:
            said = "OpenRouter says there were too many requests. Wait a moment and try again."
        elif code in (404, 503) and self._zdr:
            said = ("No provider that keeps no data serves this model right now. Choose another "
                    "model, or turn off 'Only providers that keep no data'.")  # fmt: skip
        else:
            said = f"{name} did not answer ({code or 'no connection'})."
        return f"{said} {BACK_HOME}"
