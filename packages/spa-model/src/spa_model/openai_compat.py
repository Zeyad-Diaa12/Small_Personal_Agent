"""Backend for OpenAI-compatible chat endpoints, e.g. llama.cpp's ``llama-server``.

Standard library only. Connects to loopback addresses unless ``allow_remote=True``.
"""

from __future__ import annotations

import base64
import http.client
import json
import math
import re
import string
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from urllib.parse import urlparse

from spa_model.abort import Inflight
from spa_model.backend import BackendError, Stopped
from spa_model.types import (
    BackendInfo,
    GenerationConfig,
    Message,
    ModelResponse,
    Timings,
    ToolCall,
    ToolSpec,
    Usage,
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# Thinking a server left in the answer (ADR-0056): whole blocks, a block cut off at the length
# limit, and the end of one whose opening tag was part of the prompt template.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.DOTALL | re.IGNORECASE)
_THINK_TAIL = re.compile(r"\A.*?</think>", re.DOTALL | re.IGNORECASE)
CHARS_PER_TOKEN = 4  # to estimate thinking tokens a server did not count


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class OpenAICompatBackend:
    def __init__(
        self,
        model: str,
        base_url: str = "http://127.0.0.1:8080/v1",
        *,
        api_key: str | None = None,
        timeout_s: float = 300.0,
        allow_remote: bool = False,
        engine: str | None = "llama.cpp",
        engine_version: str | None = None,
        quantization: str | None = None,
        extra_body: dict[str, Any] | None = None,
        supports_thinking: bool = False,
        remote_thinking: bool = False,
    ) -> None:
        """``extra_body`` is merged into every chat request (e.g. OpenRouter's routing rules).
        With ``allow_remote`` the llama.cpp-only endpoints (``/props``, ``/apply-template``)
        are never called: they would send the prompt a second time.

        ``supports_thinking`` says the model can think on request (ADR-0056). The per-request
        switch (``chat_template_kwargs.enable_thinking``) goes only to a server on this
        computer, unless ``remote_thinking`` says a remote one understands it too."""
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError(f"base_url must be http(s), got {base_url!r}")
        if not allow_remote and parsed.hostname not in LOOPBACK_HOSTS:
            raise ValueError(
                f"Refusing non-loopback host {parsed.hostname!r}; pass allow_remote=True to "
                "send prompts to another machine."
            )
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._remote = allow_remote
        self._extra_body = dict(extra_body or {})
        self.supports_thinking = supports_thinking
        self._thinking_switch = not allow_remote or remote_thinking
        self._inflight = Inflight()
        self._opener = self._inflight.opener(
            _NoRedirect(), *([] if allow_remote else [urllib.request.ProxyHandler({})])
        )
        self._info = BackendInfo(
            backend="openai-compat",
            model=model,
            engine=engine,
            engine_version=engine_version,
            quantization=quantization,
            extra={"base_url": self._base_url},
        )

    def info(self) -> BackendInfo:
        return self._info

    def abort(self) -> None:
        """End the calls in flight (Stop): each raises ``Stopped``, and the server stops."""
        self._inflight.abort()

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        config: GenerationConfig,
    ) -> ModelResponse:
        thinking = config.thinking if self._thinking_switch else None
        room = config.max_tokens
        if thinking and config.reasoning_budget:
            room += max(0, config.reasoning_budget)
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [_message_to_wire(m) for m in messages],
            "max_tokens": room,
            "temperature": config.temperature,
        }
        if config.seed is not None:
            payload["seed"] = config.seed
        if tools:
            payload["tools"] = [_tool_to_wire(t) for t in tools]
        payload.update(self._extra_body)
        if thinking is not None:
            # Merged with any template switches the configuration already sends.
            kwargs = payload.get("chat_template_kwargs")
            payload["chat_template_kwargs"] = {
                **(kwargs if isinstance(kwargs, dict) else {}),
                "enable_thinking": thinking,
            }

        start = time.perf_counter()
        body = self._request("POST", "/chat/completions", payload, self._timeout_s)
        latency = time.perf_counter() - start
        return _parse_response(body, latency)

    def check(self, timeout_s: float = 10.0) -> list[str]:
        """Quickly confirm an OpenAI-compatible server is answering; return its model ids.

        Raises ``BackendError`` if nothing answers in time or the reply is not the expected shape,
        e.g. when an unrelated program occupies the port.
        """
        body = self._request("GET", "/models", None, timeout_s)
        data = body.get("data")
        if not isinstance(data, list):
            raise BackendError(
                f"{self._base_url} answered, but not like an OpenAI-compatible server "
                "(no model list at /models). Is another program using this port?"
            )
        served = [str(m.get("id")) for m in data if isinstance(m, dict)]
        extra: dict[str, Any] = {**self._info.extra, "served_models": served}
        props = self._server_props(timeout_s)
        if props:
            extra["server_props"] = props
        self._info = replace(self._info, extra=extra)
        return served

    def count_tokens(
        self, messages: Sequence[Message], tools: Sequence[ToolSpec], timeout_s: float = 5.0
    ) -> int:
        """The exact prompt size of a request, in tokens, from llama.cpp's own chat template
        (``/apply-template``) and tokenizer (``/tokenize``). Raises ``BackendError`` where the
        server has neither (other servers, or while the model loads)."""
        if self._remote:
            raise BackendError("A remote server cannot count tokens for SPA.")
        root = self._base_url.removesuffix("/v1")
        payload: dict[str, Any] = {"messages": [_message_to_wire(m) for m in messages]}
        if tools:
            payload["tools"] = [_tool_to_wire(t) for t in tools]
        prompt = self._request("POST", "/apply-template", payload, timeout_s, base=root)
        text = prompt.get("prompt")
        if not isinstance(text, str):
            raise BackendError("The model server did not return a chat prompt.")
        body = self._request("POST", "/tokenize", {"content": text}, timeout_s, base=root)
        tokens = body.get("tokens")
        if not isinstance(tokens, list):
            raise BackendError("The model server did not return tokens.")
        return len(tokens)

    def choose(
        self, system: str, user: str, options: int, timeout_s: float = 60.0
    ) -> list[float] | None:
        """How likely the model is to answer with each of the first ``options`` letters
        (A, B, …) as its next token, adding up to 1. One token, with thinking off, through
        llama.cpp's own chat template; the conversation's cached prompt is left alone.
        None for a remote server, or when the model was not really answering with a letter
        (together they got less than half of its chances)."""
        if self._remote:
            return None
        root = self._base_url.removesuffix("/v1")

        def post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
            return self._request("POST", path, payload, timeout_s, base=root)

        try:
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            template = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}}
            prompt = str(post("/apply-template", template)["prompt"])
            tokenize = {
                "content": prompt,
                "add_special": not prompt.startswith("<bos>"),
                "parse_special": True,
            }
            completion = {
                "prompt": post("/tokenize", tokenize)["tokens"],
                "n_predict": 1,
                "n_probs": 200,
                "temperature": 0,
                "cache_prompt": False,
            }
            top = post("/completion", completion)["completion_probabilities"][0]["top_logprobs"]
            seen = {str(e["token"]): float(e["logprob"]) for e in top}
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise BackendError(f"Unexpected response shape from model server: {exc}") from exc
        letters = string.ascii_uppercase[:options]
        if sum(math.exp(seen[letter]) for letter in letters if letter in seen) < 0.5:
            return None
        unlisted = min(seen.values()) - 2.0
        found = [seen.get(letter, unlisted) for letter in letters]
        weights = [math.exp(p - max(found)) for p in found]
        return [w / sum(weights) for w in weights]

    def _server_props(self, timeout_s: float) -> dict[str, Any] | None:
        """Best-effort read of llama.cpp's ``/props`` (server root); None for other servers."""
        if self._remote:
            return None
        root = self._base_url.removesuffix("/v1")
        try:
            props = self._request("GET", "/props", None, timeout_s, base=root)
        except BackendError:
            return None
        settings = props.get("default_generation_settings") or {}
        model_path = str(props.get("model_path") or "")
        return {
            "build_info": props.get("build_info"),
            "model_file": model_path.replace("\\", "/").rsplit("/", 1)[-1] or None,
            "model_ftype": props.get("model_ftype"),
            "n_ctx": settings.get("n_ctx"),
            "total_slots": props.get("total_slots"),
            "supports_tools": (props.get("chat_template_caps") or {}).get("supports_tools"),
            **(
                {"vision": props["modalities"]["vision"]}
                if isinstance(props.get("modalities"), dict)
                and isinstance(props["modalities"].get("vision"), bool)
                else {}
            ),
        }

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        timeout_s: float,
        *,
        base: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(  # noqa: S310 - scheme validated in __init__
            (base or self._base_url) + path,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers=headers,
            method=method,
        )
        epoch = self._inflight.epoch
        try:
            with self._opener.open(request, timeout=timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            # Stop shut the connection: whatever the read then raised, the call was stopped.
            if self._inflight.stopped_since(epoch):
                raise Stopped("Stopped before the model answered.") from exc
            if isinstance(exc, urllib.error.HTTPError):
                detail = exc.read().decode("utf-8", errors="replace")[:500]
                raise BackendError(f"HTTP {exc.code} from model server: {detail}") from exc
            # HTTPException: an answer cut off in the middle, as when the server ends.
            if isinstance(exc, urllib.error.URLError | OSError | http.client.HTTPException):
                raise BackendError(f"Cannot reach model server at {self._base_url}: {exc}") from exc
            if isinstance(exc, json.JSONDecodeError):
                raise BackendError(f"Model server returned invalid JSON: {exc}") from exc
            raise
        if not isinstance(body, dict):
            raise BackendError(f"Model server returned unexpected JSON: {body!r:.200}")
        return body


def _tool_to_wire(tool: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
        },
    }


def _message_to_wire(message: Message) -> dict[str, Any]:
    content: str | list[dict[str, Any]] = message.content
    if message.images:
        content = [{"type": "text", "text": message.content}] + [
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{im.mime};base64,{base64.b64encode(im.data).decode('ascii')}"
                },
            }
            for im in message.images
        ]
    wire: dict[str, Any] = {"role": message.role, "content": content}
    if message.tool_calls:
        wire["tool_calls"] = [
            {
                "id": call.id or f"call_{i}",
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": call.raw_arguments
                    if call.arguments is None
                    else json.dumps(call.arguments),
                },
            }
            for i, call in enumerate(message.tool_calls)
        ]
    if message.tool_call_id is not None:
        wire["tool_call_id"] = message.tool_call_id
    return wire


def _parse_tool_call(raw: dict[str, Any]) -> ToolCall:
    if not isinstance(raw, dict) or not isinstance(raw.get("function"), dict):
        raise BackendError("The model returned a malformed tool call.")
    function = raw["function"]
    return ToolCall.from_arguments(
        str(function.get("name", "")), function.get("arguments"), raw.get("id")
    )


def _parse_response(body: dict[str, Any], latency_s: float) -> ModelResponse:
    if not isinstance(body, dict):
        raise BackendError("Expected a model response object.")
    error = body.get("error")
    if isinstance(error, dict) and "choices" not in body:
        # OpenRouter answers 200 with only an error when a provider fails after the headers.
        raise BackendError(f"The model server failed: {str(error.get('message'))[:300]}")
    try:
        choice = body["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError) as exc:
        keys = sorted(body.keys()) if isinstance(body, dict) else type(body).__name__
        raise BackendError(f"Unexpected response shape from model server (keys={keys})") from exc
    if not isinstance(message, dict) or not isinstance(message.get("tool_calls") or [], list):
        raise BackendError("The model returned a malformed message.")
    usage = body.get("usage") or {}
    if not isinstance(usage, dict):
        raise BackendError("The model returned malformed usage data.")
    text, thought = strip_thinking(str(message.get("content") or ""))
    # A server that splits thinking out (``reasoning_content``) is counted, never returned.
    for key in ("reasoning_content", "reasoning"):
        if isinstance(message.get(key), str):
            thought += len(message[key])
    details = usage.get("completion_tokens_details")
    counted = details.get("reasoning_tokens") if isinstance(details, dict) else None
    return ModelResponse(
        text=text,
        tool_calls=tuple(_parse_tool_call(c) for c in message.get("tool_calls") or []),
        usage=Usage(
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            reasoning_tokens=(
                counted
                if isinstance(counted, int) and counted >= 0
                else math.ceil(thought / CHARS_PER_TOKEN)
            ),
        ),
        latency_s=latency_s,
        finish_reason=choice.get("finish_reason"),
        timings=_parse_timings(body.get("timings")),
    )


_THINK_TAG = re.compile(r"</?think>", re.IGNORECASE)


def strip_thinking(text: str) -> tuple[str, int]:
    """``text`` without the model's thinking, and how many characters of thinking it held
    (ADR-0056). Handles nested ``<think>`` tags and discards any unclosed tail."""
    if not _THINK_TAG.search(text):
        return text, 0
    before = len(text)
    out: list[str] = []
    pos = 0
    depth = 0
    for match in _THINK_TAG.finditer(text):
        start, end = match.span()
        is_close = match.group(0).startswith("</")
        if not is_close:
            if depth == 0 and start > pos:
                out.append(text[pos:start])
            depth += 1
            pos = end
        else:
            if depth > 0:
                depth -= 1
                pos = end
            else:
                # Unmatched closing </think>: everything before it was thinking.
                out.clear()
                pos = end
    if depth == 0 and pos < len(text):
        out.append(text[pos:])
    cleaned = "".join(out).strip()
    return cleaned, max(0, before - len(cleaned))


def _parse_timings(raw: Any) -> Timings | None:
    """llama.cpp adds per-request timings; other servers may not (then None)."""
    if not isinstance(raw, dict):
        return None

    def num(key: str) -> float | None:
        value = raw.get(key)
        return float(value) if isinstance(value, int | float) else None

    prompt_ms = num("prompt_ms")
    return Timings(
        prompt_s=None if prompt_ms is None else round(prompt_ms / 1000, 4),
        prompt_tokens_per_s=num("prompt_per_second"),
        generation_tokens_per_s=num("predicted_per_second"),
    )
