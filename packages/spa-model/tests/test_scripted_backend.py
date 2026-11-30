from __future__ import annotations

import pytest
from spa_model import (
    BackendError,
    GenerationConfig,
    Message,
    ModelBackend,
    ModelResponse,
    ScriptedBackend,
    ToolSpec,
)

USER = [Message(role="user", content="hi")]


def test_returns_queued_responses_in_order() -> None:
    backend = ScriptedBackend([ModelResponse.of_text("a"), ModelResponse.of_call("t", {"x": 1})])
    assert isinstance(backend, ModelBackend)
    assert backend.generate(USER, [], GenerationConfig()).text == "a"
    assert backend.generate(USER, [], GenerationConfig()).tool_calls[0].arguments == {"x": 1}
    with pytest.raises(BackendError):
        backend.generate(USER, [], GenerationConfig())


def test_callable_script_sees_messages_and_tools() -> None:
    def respond(messages, tools) -> ModelResponse:
        return ModelResponse.of_text(f"{len(messages)}:{','.join(t.name for t in tools)}")

    tool = ToolSpec(name="t", description="", input_schema={"type": "object"})
    backend = ScriptedBackend(respond, name="echo")
    assert backend.generate(USER, [tool], GenerationConfig()).text == "1:t"
    assert backend.info().model == "echo"


def test_toolspec_mcp_round_trip() -> None:
    mcp = {"name": "t", "description": "d", "inputSchema": {"type": "object", "properties": {}}}
    assert ToolSpec.from_mcp(mcp).to_mcp() == mcp
