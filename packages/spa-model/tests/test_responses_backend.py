"""The ChatGPT plan backend (Responses API, ADR-0043) against a local fake server."""

from __future__ import annotations

import json
from typing import Any

import pytest
from spa_model import (
    BackendError,
    GenerationConfig,
    Image,
    Message,
    ResponsesBackend,
    ResponsesError,
    ToolCall,
    ToolSpec,
)

TOOL = ToolSpec("read_file", "Read a file.", {"type": "object", "properties": {}})
CONFIG = GenerationConfig(max_tokens=512, temperature=0.2, seed=7)


def sse(*events: dict[str, Any]) -> str:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def done(usage: dict[str, int] | None = None) -> dict[str, Any]:
    return {"type": "response.completed", "response": {"usage": usage or {}}}


def backend(fake_server: Any) -> ResponsesBackend:
    return ResponsesBackend("gpt-test", lambda: "token-123", base_url=fake_server.base_url)


@pytest.mark.parametrize("raw", [False, 0, [], None, "", '{"value":NaN}', '{"x":0,"x":1}'])
def test_invalid_tool_input_does_not_become_a_valid_call(raw: Any) -> None:
    from spa_model.responses import _call

    call = _call({"name": "sample", "arguments": raw})
    assert call.arguments is None
    assert call.raw_arguments == (raw if isinstance(raw, str) else json.dumps(raw))


def test_stream_latency_includes_model_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from spa_model import responses

    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(responses, "time", SimpleNamespace(perf_counter=lambda: clock.now))

    def events():
        clock.now += 3
        yield done()

    response = responses._read_stream(events(), clock.now)
    assert response.latency_s == 3


def test_text_reply_and_usage(fake_server) -> None:
    message = {"type": "message", "role": "assistant",
               "content": [{"type": "output_text", "text": "Hello!"}]}  # fmt: skip
    fake_server.handler = lambda p: (200, sse(
        {"type": "response.output_text.delta", "delta": "Hel"},
        {"type": "response.output_item.done", "item": message},
        done({"input_tokens": 12, "output_tokens": 3}),
    ))  # fmt: skip
    out = backend(fake_server).generate([Message("user", "hi")], [], CONFIG)
    assert out.text == "Hello!" and out.tool_calls == ()
    assert (out.usage.prompt_tokens, out.usage.completion_tokens) == (12, 3)
    assert fake_server.headers[-1]["Authorization"] == "Bearer token-123"


def test_request_follows_the_plan_route_rules(fake_server) -> None:
    """System prompt as instructions, later system notes as developer messages, tools in one
    namespace, store off and streaming on, and none of the fields the route refuses."""
    fake_server.handler = lambda p: (200, sse(done()))
    history = [
        Message("system", "You are SPA."),
        Message("system", "Summary of the chat so far."),
        Message("user", "look", images=(Image("image/png", b"\x89PNG"),)),
        Message("assistant", "", tool_calls=(ToolCall("read_file", {"path": "a"}, None, "c1"),)),
        Message("tool", "file text", tool_call_id="c1"),
    ]
    backend(fake_server).generate(history, [TOOL], CONFIG)
    body = fake_server.requests[-1]
    assert body["instructions"] == "You are SPA."
    assert body["store"] is False and body["stream"] is True and body["model"] == "gpt-test"
    for refused in ("temperature", "max_output_tokens", "seed", "top_p", "previous_response_id"):
        assert refused not in body
    items = body["input"]
    assert items[0] == {"role": "developer", "content": "Summary of the chat so far."}
    assert all(i.get("role") != "system" for i in items)
    user = items[1]["content"]
    assert user[0] == {"type": "input_text", "text": "look"}
    assert user[1]["type"] == "input_image" and user[1]["image_url"].startswith("data:image/png;")
    call, result = items[2], items[3]
    assert call["type"] == "function_call" and call["call_id"] == "c1"
    assert json.loads(call["arguments"]) == {"path": "a"} and call["namespace"] == "spa"
    assert result == {"type": "function_call_output", "call_id": "c1", "output": "file text"}
    (ns,) = body["tools"]
    assert ns["type"] == "namespace" and ns["name"] == "spa"
    assert ns["tools"][0]["type"] == "function" and ns["tools"][0]["name"] == "read_file"


def test_function_calls_come_back_as_tool_calls(fake_server) -> None:
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_9", "namespace": "spa",
            "name": "read_file", "arguments": "{\"path\": \"C:/a.txt\"}"}  # fmt: skip
    fake_server.handler = lambda p: (200, sse(
        {"type": "response.output_item.done", "item": call}, done()
    ))  # fmt: skip
    out = backend(fake_server).generate([Message("user", "read it")], [TOOL], CONFIG)
    assert out.tool_calls == (
        ToolCall("read_file", {"path": "C:/a.txt"}, '{"path": "C:/a.txt"}', "call_9"),
    )
    assert out.finish_reason == "tool_calls"


@pytest.mark.parametrize(
    "events",
    [
        [{"type": "response.failed", "response": {"error": {
            "code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}}}],
        [{"type": "response.incomplete", "response": {"incomplete_details": {"reason": "x"}}}],
        [{"type": "error", "code": "server_error", "message": "boom"}],
        [{"type": "response.output_text.delta", "delta": "half"}],  # ended without completed
    ],
)  # fmt: skip
def test_a_stream_that_does_not_complete_is_an_error(fake_server, events) -> None:
    fake_server.handler = lambda p: (200, sse(*events))
    with pytest.raises(BackendError):
        backend(fake_server).generate([Message("user", "hi")], [], CONFIG)


def test_usage_limit_errors_carry_their_code(fake_server) -> None:
    fake_server.handler = lambda p: (429, {"error": {
        "code": "subscription_sharing_usage_limit_exceeded", "message": "used up"}})  # fmt: skip
    with pytest.raises(ResponsesError) as caught:
        backend(fake_server).generate([Message("user", "hi")], [], CONFIG)
    assert caught.value.code == "subscription_sharing_usage_limit_exceeded"
    assert caught.value.status == 429


def test_model_list_keeps_only_listed_models_in_order(fake_server) -> None:
    fake_server.models_body = {"models": [
        {"slug": "gpt-b", "display_name": "GPT B", "visibility": "list"},
        {"slug": "gpt-hidden", "display_name": "Hidden", "visibility": "hide"},
        {"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"},
    ]}  # fmt: skip
    assert backend(fake_server).list_models() == [
        {"id": "gpt-b", "name": "GPT B"},
        {"id": "gpt-a", "name": "GPT A"},
    ]


def test_only_https_unless_loopback() -> None:
    with pytest.raises(ValueError):
        ResponsesBackend("m", lambda: "t", base_url="http://api.example.com/v1")
