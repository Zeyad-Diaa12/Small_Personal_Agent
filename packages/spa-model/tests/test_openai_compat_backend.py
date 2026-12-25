from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from spa_model import (
    BackendError,
    GenerationConfig,
    Image,
    Message,
    ModelBackend,
    OpenAICompatBackend,
    ToolCall,
    ToolSpec,
)

TOOL = ToolSpec(
    name="read_file",
    description="Read a file",
    input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
)


def _tool_call_body(arguments: object) -> dict:
    return {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": arguments},
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 42, "completion_tokens": 7},
    }


def test_is_a_model_backend() -> None:
    assert isinstance(OpenAICompatBackend(model="m"), ModelBackend)


@pytest.mark.parametrize("url", ["http://10.0.0.5:8080/v1", "https://api.example.com/v1"])
def test_refuses_remote_hosts_by_default(url: str) -> None:
    with pytest.raises(ValueError, match="non-loopback"):
        OpenAICompatBackend(model="m", base_url=url)


def test_allows_remote_when_explicit() -> None:
    backend = OpenAICompatBackend(
        model="m", base_url="https://api.example.com/v1", allow_remote=True
    )
    assert backend.info().extra["base_url"] == "https://api.example.com/v1"


def test_rejects_non_http_scheme() -> None:
    with pytest.raises(ValueError, match="http"):
        OpenAICompatBackend(model="m", base_url="file:///etc/passwd")


def test_sends_tools_messages_and_config(fake_server) -> None:
    backend = OpenAICompatBackend(model="test-model", base_url=fake_server.base_url)
    messages = [
        Message(role="system", content="sys"),
        Message(role="user", content="read it"),
        Message(
            role="assistant",
            tool_calls=(ToolCall(name="read_file", arguments={"path": "a.txt"}, id="c0"),),
        ),
        Message(role="tool", content="file text", tool_call_id="c0"),
    ]
    backend.generate(messages, [TOOL], GenerationConfig(max_tokens=64, temperature=0.0, seed=7))

    payload = fake_server.requests[0]
    assert payload["model"] == "test-model"
    assert payload["max_tokens"] == 64
    assert payload["seed"] == 7
    assert payload["tools"][0]["function"]["name"] == "read_file"
    assert payload["tools"][0]["function"]["parameters"] == TOOL.input_schema
    assert payload["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"path": "a.txt"}'
    assert payload["messages"][3] == {"role": "tool", "content": "file text", "tool_call_id": "c0"}


def test_sends_images_as_data_urls(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    shot = Image("image/png", b"\x89PNG fake")
    assert "fake" not in repr(shot)
    backend.generate([Message("user", "what is this?", images=(shot,))], [], GenerationConfig())
    content = fake_server.requests[0]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "what is this?"}
    assert content[1]["image_url"]["url"] == "data:image/png;base64,iVBORyBmYWtl"


def test_omits_tools_when_none_offered(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    backend.generate([Message(role="user", content="hi")], [], GenerationConfig())
    assert "tools" not in fake_server.requests[0]


def test_parses_tool_call_with_string_arguments(fake_server) -> None:
    fake_server.handler = lambda payload: (200, _tool_call_body('{"path": "notes.txt"}'))
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    response = backend.generate([Message(role="user", content="x")], [TOOL], GenerationConfig())

    assert response.text == ""
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls[0].name == "read_file"
    assert response.tool_calls[0].arguments == {"path": "notes.txt"}
    assert response.usage.prompt_tokens == 42
    assert response.latency_s >= 0


def test_parses_tool_call_with_object_arguments(fake_server) -> None:
    fake_server.handler = lambda payload: (200, _tool_call_body({"path": "x"}))
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    response = backend.generate([Message(role="user", content="x")], [TOOL], GenerationConfig())
    assert response.tool_calls[0].arguments == {"path": "x"}


@pytest.mark.parametrize(
    "bad", ['{"path": ', '["not", "an", "object"]', "", '{"count":1e400}', '{"k":1,"k":2}']
)
def test_unparsable_arguments_are_kept_raw(fake_server, bad: str) -> None:
    fake_server.handler = lambda payload: (200, _tool_call_body(bad))
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    call = backend.generate(
        [Message(role="user", content="x")], [TOOL], GenerationConfig()
    ).tool_calls[0]
    assert call.arguments is None
    assert call.raw_arguments == bad


def test_http_error_raises_backend_error(fake_server) -> None:
    fake_server.handler = lambda payload: (500, {"error": "boom"})
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    with pytest.raises(BackendError, match="HTTP 500"):
        backend.generate([Message(role="user", content="x")], [], GenerationConfig())


def test_unexpected_shape_raises_backend_error(fake_server) -> None:
    fake_server.handler = lambda payload: (200, {"nope": True})
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    with pytest.raises(BackendError, match="Unexpected response"):
        backend.generate([Message(role="user", content="x")], [], GenerationConfig())


def test_check_returns_served_models(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    assert backend.check() == ["fake-model"]
    assert backend.info().extra["served_models"] == ["fake-model"]
    assert "server_props" not in backend.info().extra  # /props is optional


def test_check_records_llama_cpp_props(fake_server) -> None:
    fake_server.props_body = {
        "build_info": "b12870-c2d2fc6a1",
        "model_path": r"F:\models\gguf\Qwen3-4B-Q4_K_M.gguf",
        "model_ftype": "Q4_K - Medium",
        "total_slots": 4,
        "default_generation_settings": {"n_ctx": 8192},
        "chat_template_caps": {"supports_tools": True},
    }
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    backend.check()
    assert backend.info().extra["server_props"] == {
        "build_info": "b12870-c2d2fc6a1",
        "model_file": "Qwen3-4B-Q4_K_M.gguf",
        "model_ftype": "Q4_K - Medium",
        "n_ctx": 8192,
        "total_slots": 4,
        "supports_tools": True,
    }


def test_check_rejects_non_openai_reply(fake_server) -> None:
    fake_server.models_body = {"status": "something else"}
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    with pytest.raises(BackendError, match="another program"):
        backend.check()


def test_check_fails_fast_on_a_silent_port(silent_port: int) -> None:
    backend = OpenAICompatBackend(model="m", base_url=f"http://127.0.0.1:{silent_port}/v1")
    with pytest.raises(BackendError, match="Cannot reach"):
        backend.check(timeout_s=0.5)


def test_count_tokens_uses_the_servers_template_and_tokenizer(fake_server) -> None:
    def handler(payload: dict) -> tuple[int, object]:
        if "messages" in payload:  # /apply-template
            return 200, {"prompt": "<|im_start|>user\nhi<|im_end|>"}
        return 200, {"tokens": [1, 2, 3, 4, 5]}  # /tokenize

    fake_server.handler = handler
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    assert backend.count_tokens([Message(role="user", content="hi")], [TOOL]) == 5
    template, tokenize = fake_server.requests
    assert template["messages"] == [{"role": "user", "content": "hi"}]
    assert template["tools"][0]["function"]["name"] == "read_file"
    assert tokenize == {"content": "<|im_start|>user\nhi<|im_end|>"}


def test_count_tokens_fails_cleanly_where_the_server_cannot_count(fake_server) -> None:
    fake_server.handler = lambda payload: (404, {"error": "not found"})
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    with pytest.raises(BackendError):
        backend.count_tokens([Message(role="user", content="hi")], [])


def test_unreachable_server_raises_backend_error() -> None:
    backend = OpenAICompatBackend(model="m", base_url="http://127.0.0.1:9/v1", timeout_s=2)
    with pytest.raises(BackendError, match="Cannot reach"):
        backend.generate([Message(role="user", content="x")], [], GenerationConfig())


def test_an_answer_cut_off_in_the_middle_raises_backend_error() -> None:
    class Half(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "500")
            self.end_headers()
            self.wfile.write(b"{")
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Half)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        backend = OpenAICompatBackend(model="m", base_url=url, timeout_s=10)
        with pytest.raises(BackendError, match="Cannot reach"):
            backend.generate([Message(role="user", content="x")], [], GenerationConfig())
    finally:
        server.shutdown()
        server.server_close()


def test_llama_cpp_timings_are_parsed() -> None:
    from spa_model.openai_compat import _parse_timings

    timings = _parse_timings(
        {"prompt_ms": 250.0, "prompt_per_second": 1200.5, "predicted_per_second": 64.2}
    )
    assert timings is not None
    assert timings.prompt_s == 0.25
    assert timings.generation_tokens_per_s == 64.2
    assert _parse_timings(None) is None


def test_remote_servers_get_extra_fields_and_no_llama_cpp_requests(fake_server) -> None:
    """OpenRouter (ADR-0043): the zero-data-retention field goes with every call, and the
    llama.cpp-only endpoints are never asked, so no prompt goes anywhere twice."""
    backend = OpenAICompatBackend(
        "or/model", fake_server.base_url, api_key="k", allow_remote=True,
        extra_body={"provider": {"zdr": True}}, engine="openrouter",
    )  # fmt: skip
    backend.generate([Message("user", "hi")], [], GenerationConfig())
    assert fake_server.requests[-1]["provider"] == {"zdr": True}
    sent = len(fake_server.requests)
    with pytest.raises(BackendError):
        backend.count_tokens([Message("user", "hi")], [])
    assert len(fake_server.requests) == sent


def test_an_error_inside_a_200_reply_is_an_error(fake_server) -> None:
    """OpenRouter can answer 200 with only an error object when a provider fails."""
    fake_server.handler = lambda p: (200, {"error": {"code": 502, "message": "provider down"}})
    backend = OpenAICompatBackend("m", fake_server.base_url, allow_remote=True)
    with pytest.raises(BackendError, match="provider down"):
        backend.generate([Message("user", "hi")], [], GenerationConfig())


def _answers(tokens: dict[str, float]):
    """llama.cpp's three calls for one next-token question; payloads tell them apart."""

    def handler(payload: dict) -> tuple[int, dict]:
        if "messages" in payload:
            return 200, {"prompt": "<templated>"}
        if "content" in payload:
            return 200, {"tokens": [1, 2, 3]}
        top = [{"token": t, "logprob": p} for t, p in tokens.items()]
        return 200, {"completion_probabilities": [{"top_logprobs": top}]}

    return handler


def test_choose_reads_how_likely_each_letter_is(fake_server) -> None:
    fake_server.handler = _answers({"A": -0.1, "B": -2.4, "The": -5.0})
    chances = OpenAICompatBackend("m", fake_server.base_url).choose("system", "user", 2)
    assert chances is not None
    first, second = chances
    assert first == pytest.approx(0.909, abs=0.001) and first + second == pytest.approx(1)
    template, tokenize, completion = fake_server.requests
    assert template["chat_template_kwargs"] == {"enable_thinking": False}
    assert tokenize == {"content": "<templated>", "add_special": True, "parse_special": True}
    assert completion["prompt"] == [1, 2, 3]
    assert (completion["n_predict"], completion["temperature"]) == (1, 0)
    assert completion["cache_prompt"] is False


def test_choose_gives_an_unlisted_letter_a_small_chance(fake_server) -> None:
    fake_server.handler = _answers({"A": -0.1, "The": -5.0})
    chances = OpenAICompatBackend("m", fake_server.base_url).choose("s", "u", 2)
    assert chances is not None
    first, second = chances
    assert 0 < second < 0.01 < 0.99 < first


def test_choose_says_nothing_when_no_letter_is_likely(fake_server) -> None:
    fake_server.handler = _answers({"The": -0.1})
    assert OpenAICompatBackend("m", fake_server.base_url).choose("s", "u", 2) is None


def test_choose_says_nothing_when_the_model_meant_something_else(fake_server) -> None:
    """A letter far down the list must not be read as a confident answer."""
    fake_server.handler = _answers({"The": -0.01, "B": -12.0})
    assert OpenAICompatBackend("m", fake_server.base_url).choose("s", "u", 2) is None


def test_choose_is_never_sent_to_a_remote_server() -> None:
    backend = OpenAICompatBackend("m", "https://api.example.com/v1", allow_remote=True)
    assert backend.choose("s", "u", 2) is None


def test_choose_reports_a_server_that_cannot(fake_server) -> None:
    fake_server.handler = lambda payload: (404, {"error": "no such path"})
    with pytest.raises(BackendError):
        OpenAICompatBackend("m", fake_server.base_url).choose("s", "u", 2)
