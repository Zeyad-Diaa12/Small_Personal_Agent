"""Per-request thinking (ADR-0056): what is sent, and that thinking text never comes back."""

from __future__ import annotations

import pytest
from spa_model import (
    GenerationConfig,
    Message,
    ModelBackend,
    ModelResponse,
    OpenAICompatBackend,
    ScriptedBackend,
)
from spa_model.openai_compat import strip_thinking

USER = [Message(role="user", content="hi")]


def _answer(content: object, usage: dict | None = None, **message: object) -> dict:
    return {
        "choices": [{"finish_reason": "stop", "message": {"content": content, **message}}],
        "usage": usage or {"prompt_tokens": 5, "completion_tokens": 9},
    }


def test_config_defaults_leave_thinking_alone() -> None:
    config = GenerationConfig()
    assert config.thinking is None
    assert config.reasoning_budget is None


def test_nothing_about_thinking_is_sent_by_default(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    backend.generate(USER, [], GenerationConfig(max_tokens=64))
    payload = fake_server.requests[0]
    assert "chat_template_kwargs" not in payload
    assert payload["max_tokens"] == 64
    assert backend.supports_thinking is False


@pytest.mark.parametrize("thinking", [True, False])
def test_sends_the_switch_when_asked(fake_server, thinking: bool) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url, supports_thinking=True)
    backend.generate(USER, [], GenerationConfig(max_tokens=64, thinking=thinking))
    assert fake_server.requests[0]["chat_template_kwargs"] == {"enable_thinking": thinking}
    assert backend.supports_thinking is True


def test_reasoning_budget_adds_room_only_while_thinking(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    backend.generate(USER, [], GenerationConfig(max_tokens=64, thinking=True, reasoning_budget=200))
    backend.generate(
        USER, [], GenerationConfig(max_tokens=64, thinking=False, reasoning_budget=200)
    )
    assert fake_server.requests[0]["max_tokens"] == 264
    assert fake_server.requests[1]["max_tokens"] == 64
    # No invented wire field for the budget.
    assert "reasoning_budget" not in fake_server.requests[0]


def test_switch_merges_with_configured_template_kwargs(fake_server) -> None:
    backend = OpenAICompatBackend(
        model="m",
        base_url=fake_server.base_url,
        extra_body={"chat_template_kwargs": {"custom": 1, "enable_thinking": True}},
    )
    backend.generate(USER, [], GenerationConfig(thinking=False))
    backend.generate(USER, [], GenerationConfig())
    assert fake_server.requests[0]["chat_template_kwargs"] == {
        "custom": 1,
        "enable_thinking": False,
    }
    # Without a per-request choice the configuration is sent as it is.
    assert fake_server.requests[1]["chat_template_kwargs"] == {
        "custom": 1,
        "enable_thinking": True,
    }


def test_never_sends_the_switch_to_a_remote_server_unless_configured(fake_server) -> None:
    url = fake_server.base_url.replace("127.0.0.1", "localhost")
    remote = OpenAICompatBackend(model="m", base_url=url, allow_remote=True)
    remote.generate(USER, [], GenerationConfig(thinking=True, reasoning_budget=100))
    assert "chat_template_kwargs" not in fake_server.requests[0]
    assert fake_server.requests[0]["max_tokens"] == 512

    opted_in = OpenAICompatBackend(model="m", base_url=url, allow_remote=True, remote_thinking=True)
    opted_in.generate(USER, [], GenerationConfig(thinking=True))
    assert fake_server.requests[1]["chat_template_kwargs"] == {"enable_thinking": True}


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("<think>plan the steps</think>\n\nThe answer.", "The answer."),
        ("Before <THINK>x</THINK> after", "Before  after"),
        ("<think>still thinking when the room ran out", ""),
        ("the template opened it</think>Answer", "Answer"),
        ("No thinking here.", "No thinking here."),
    ],
)
def test_strip_thinking(content: str, expected: str) -> None:
    text, removed = strip_thinking(content)
    assert text == expected
    assert (removed > 0) == (content != expected)


def test_thinking_text_never_reaches_the_caller(fake_server) -> None:
    fake_server.handler = lambda payload: (
        200,
        _answer("<think>" + "secret plan " * 40 + "</think>Done.", reasoning_content="more"),
    )
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    response = backend.generate(USER, [], GenerationConfig(thinking=True))
    assert response.text == "Done."
    assert "secret" not in repr(response)
    assert "more" not in response.text
    assert response.usage.reasoning_tokens > 100


def test_reasoning_tokens_prefer_the_server_count(fake_server) -> None:
    usage = {
        "prompt_tokens": 5,
        "completion_tokens": 50,
        "completion_tokens_details": {"reasoning_tokens": 42},
    }
    fake_server.handler = lambda payload: (200, _answer("<think>x</think>ok", usage))
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    response = backend.generate(USER, [], GenerationConfig())
    assert response.text == "ok"
    assert response.usage.reasoning_tokens == 42


def test_plain_answers_count_no_reasoning(fake_server) -> None:
    backend = OpenAICompatBackend(model="m", base_url=fake_server.base_url)
    assert backend.generate(USER, [], GenerationConfig()).usage.reasoning_tokens == 0


def test_scripted_backend_records_every_config() -> None:
    backend = ScriptedBackend([ModelResponse.of_text("a"), ModelResponse.of_text("b")])
    assert isinstance(backend, ModelBackend)
    assert backend.supports_thinking is False
    backend.generate(USER, [], GenerationConfig(thinking=True, reasoning_budget=10))
    backend.generate(USER, [], GenerationConfig())
    assert [c.thinking for c in backend.configs] == [True, None]
    assert backend.configs[0].reasoning_budget == 10


def test_scripted_backend_can_play_a_thinking_model() -> None:
    backend = ScriptedBackend(lambda m, t: ModelResponse.of_text("x"), supports_thinking=True)
    assert backend.supports_thinking is True
    assert backend.generate(USER, [], GenerationConfig()).text == "x"
