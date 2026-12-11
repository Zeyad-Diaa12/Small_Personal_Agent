"""Backend for OpenAI's Responses API as the ChatGPT plan route uses it (ADR-0043).

Standard library only. The route has rules of its own: ``store: false`` and ``stream: true``,
the whole history in ``input`` on every call, the system prompt as ``instructions`` and no
``system`` items, tools grouped in a namespace, and no sampling or length fields. A call
succeeds only when the stream sends ``response.completed``.

The access token comes from ``token()`` on every call, so the caller can refresh it.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from typing import Any
from urllib.parse import urlparse

from spa_model.abort import Inflight
from spa_model.backend import BackendError, Stopped
from spa_model.openai_compat import LOOPBACK_HOSTS
from spa_model.types import (
    BackendInfo,
    GenerationConfig,
    Message,
    ModelResponse,
    ToolCall,
    ToolSpec,
    Usage,
)

OPENAI_API = "https://api.openai.com/v1"
NAMESPACE = "spa"  # every SPA tool sits in this one namespace


class ResponsesError(BackendError):
    """The server refused or failed the call; ``code`` is its error code when it gave one."""

    def __init__(self, message: str, code: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class ResponsesBackend:
    def __init__(
        self,
        model: str,
        token: Callable[[], str],
        *,
        base_url: str = OPENAI_API,
        timeout_s: float = 300.0,
        engine: str = "chatgpt",
    ) -> None:
        parsed = urlparse(base_url)
        local = parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS
        if parsed.scheme != "https" and not local:
            raise ValueError(f"base_url must be https, got {base_url!r}")
        self._model = model
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._inflight = Inflight()
        self._opener = self._inflight.opener(_NoRedirect())
        self._info = BackendInfo(backend="openai-responses", model=model, engine=engine)

    def info(self) -> BackendInfo:
        return self._info

    def abort(self) -> None:
        """End the calls in flight (Stop): each raises ``Stopped``."""
        self._inflight.abort()

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        config: GenerationConfig,
    ) -> ModelResponse:
        """One assistant turn. ``config`` is not sent: the route refuses length and sampling
        fields, so the model decides how long its answer is."""
        start = time.perf_counter()
        epoch = self._inflight.epoch
        try:
            payload = build_request(self._model, messages, tools)
            with self._open("POST", "/responses", payload) as resp:
                return _read_stream(_events(resp), time.perf_counter() - start)
        except Exception as exc:
            if self._inflight.stopped_since(epoch):
                raise Stopped("Stopped before the model answered.") from exc
            raise

    def list_models(self, timeout_s: float = 20.0) -> list[dict[str, str]]:
        """The models this account may use, in the server's order: ``{"id", "name"}``."""
        with self._open("GET", "/models", None, timeout_s) as resp:
            try:
                body = json.loads(resp.read().decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise BackendError("The model list was not valid JSON.") from exc
        rows = body.get("models") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise BackendError("The server did not return a model list.")
        return [
            {"id": str(m["slug"]), "name": str(m.get("display_name") or m["slug"])}
            for m in rows
            if isinstance(m, dict) and m.get("slug") and m.get("visibility") == "list"
        ]

    def _open(
        self, method: str, path: str, payload: dict[str, Any] | None, timeout_s: float = 0
    ) -> Any:
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            self._base_url + path,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._token()}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream" if payload is not None else "application/json",
            },
            method=method,
        )
        try:
            return self._opener.open(request, timeout=timeout_s or self._timeout_s)
        except urllib.error.HTTPError as exc:
            raise _http_error(exc) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BackendError(f"Cannot reach {urlparse(self._base_url).hostname}: {exc}") from exc


def build_request(
    model: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
) -> dict[str, Any]:
    """The request body: kept in one place, since the route is a preview and may change."""
    rest = list(messages)
    instructions = rest.pop(0).content if rest and rest[0].role == "system" else ""
    items: list[dict[str, Any]] = []
    for m in rest:
        items += _items(m)
    body: dict[str, Any] = {"model": model, "input": items, "store": False, "stream": True}
    if instructions:
        body["instructions"] = instructions
    if tools:
        body["tools"] = [
            {
                "type": "namespace",
                "name": NAMESPACE,
                "description": "SPA's tools on the user's computer.",
                "tools": [
                    {
                        "type": "function",
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                        "strict": False,
                    }
                    for t in tools
                ],
            }
        ]
    return body


def _items(m: Message) -> list[dict[str, Any]]:
    if m.role == "system":
        return [{"role": "developer", "content": m.content}]
    if m.role == "tool":
        return [{"type": "function_call_output", "call_id": m.tool_call_id or "call_0",
                 "output": m.content}]  # fmt: skip
    if m.role == "user":
        if not m.images:
            return [{"role": "user", "content": m.content}]
        parts: list[dict[str, Any]] = [{"type": "input_text", "text": m.content}]
        for im in m.images:
            data = base64.b64encode(im.data).decode("ascii")
            parts.append({"type": "input_image", "image_url": f"data:{im.mime};base64,{data}"})
        return [{"role": "user", "content": parts}]
    out: list[dict[str, Any]] = []
    if m.content:
        out.append({"role": "assistant", "content": m.content})
    for i, call in enumerate(m.tool_calls):
        arguments = call.raw_arguments if call.arguments is None else json.dumps(call.arguments)
        out.append({
            "type": "function_call", "call_id": call.id or f"call_{i}", "namespace": NAMESPACE,
            "name": call.name, "arguments": arguments or "{}",
        })  # fmt: skip
    return out


def _events(resp: Any) -> Iterator[dict[str, Any]]:
    """Server-sent events: each ``data:`` block parsed as JSON."""
    data: list[str] = []
    with resp:
        for raw in resp:
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                yield _event("\n".join(data))
                data = []
        if data:
            yield _event("\n".join(data))


def _event(text: str) -> dict[str, Any]:
    if text == "[DONE]":
        return {"type": "done"}
    try:
        event = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BackendError("The model server sent a broken event.") from exc
    return event if isinstance(event, dict) else {}


def _read_stream(events: Iterator[dict[str, Any]], latency_s: float) -> ModelResponse:
    texts: list[str] = []
    calls: list[ToolCall] = []
    for event in events:
        kind = event.get("type")
        if kind == "response.output_item.done":
            item = event.get("item") or {}
            if item.get("type") == "message":
                texts += [
                    str(c.get("text", ""))
                    for c in item.get("content") or []
                    if c.get("type") == "output_text"
                ]
            elif item.get("type") == "function_call":
                calls.append(_call(item))
        elif kind == "response.completed":
            response = event.get("response") or {}
            if not texts and not calls:  # no item events: read the finished output instead
                for item in response.get("output") or []:
                    if item.get("type") == "function_call":
                        calls.append(_call(item))
                    elif item.get("type") == "message":
                        texts += [str(c.get("text", "")) for c in item.get("content") or []
                                  if c.get("type") == "output_text"]  # fmt: skip
            usage = response.get("usage") or {}
            return ModelResponse(
                text="".join(texts),
                tool_calls=tuple(calls),
                usage=Usage(usage.get("input_tokens"), usage.get("output_tokens")),
                latency_s=latency_s,
                finish_reason="tool_calls" if calls else "stop",
            )
        elif kind == "response.failed":
            error = (event.get("response") or {}).get("error") or {}
            raise ResponsesError(_say(error.get("message"), error.get("code")), error.get("code"))
        elif kind == "response.incomplete":
            details = (event.get("response") or {}).get("incomplete_details") or {}
            raise ResponsesError(f"The answer stopped early ({details.get('reason', 'unknown')}).")
        elif kind == "error":
            raise ResponsesError(_say(event.get("message"), event.get("code")), event.get("code"))
    raise BackendError("The model server stopped before the answer was complete.")


def _call(item: dict[str, Any]) -> ToolCall:
    raw = str(item.get("arguments") or "")
    try:
        parsed = json.loads(raw) if raw.strip() else {}
        arguments = parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        arguments = None
    return ToolCall(
        str(item.get("name", "")), arguments, raw, item.get("call_id") or item.get("id")
    )


def _say(message: Any, code: Any) -> str:
    text = str(message or "the model server reported an error")[:300]
    return f"{text} ({code})" if code else text


def _http_error(exc: urllib.error.HTTPError) -> ResponsesError:
    raw = exc.read().decode("utf-8", errors="replace")[:2000]
    code = None
    message = raw[:300]
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        body = None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            code = error.get("code") if isinstance(error.get("code"), str) else None
            message = str(error.get("message") or message)
        elif "detail" in body:
            message = str(body["detail"])
    return ResponsesError(f"HTTP {exc.code}: {_say(message, code)}", code, exc.code)
