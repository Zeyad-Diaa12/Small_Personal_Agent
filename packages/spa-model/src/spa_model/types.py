"""Engine-independent types shared by all model backends."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class ToolSpec:
    """A tool as the model sees it. Field names mirror MCP tool definitions (ADR-0011)."""

    name: str
    description: str
    input_schema: dict[str, Any]

    @classmethod
    def from_mcp(cls, data: dict[str, Any]) -> ToolSpec:
        """Build from an MCP-style tool definition (``name``, ``description``, ``inputSchema``)."""
        return cls(
            name=data["name"],
            description=data.get("description", ""),
            input_schema=data.get("inputSchema", {"type": "object", "properties": {}}),
        )

    def to_mcp(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


@dataclass(frozen=True)
class ToolCall:
    """A tool call produced by the model.

    ``arguments`` is ``None`` when the model emitted arguments that could not be parsed as a JSON
    object; ``raw_arguments`` then holds what it produced.
    """

    name: str
    arguments: dict[str, Any] | None
    raw_arguments: str | None = None
    id: str | None = None

    @classmethod
    def from_arguments(cls, name: str, raw: Any, call_id: str | None) -> ToolCall:
        """Decode tool input consistently. Invalid input must never become a no-arg call."""

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("Repeated argument")
            return obj

        text = raw if isinstance(raw, str) else json.dumps(raw)
        try:
            value = json.loads(text, object_pairs_hook=unique)
            if isinstance(value, dict):
                # Reject non-finite values, including overflows such as 1e400.
                json.dumps(value, allow_nan=False)
                return cls(name, value, text, call_id)
        except (ValueError, RecursionError):
            pass
        return cls(name, None, text, call_id)


@dataclass(frozen=True)
class Image:
    """An image for a model that can see (ADR-0030). Kept in memory only, never stored."""

    mime: str  # e.g. "image/png"
    data: bytes

    def __repr__(self) -> str:  # never dump image bytes into logs or test output
        return f"Image({self.mime}, {len(self.data)} bytes)"


@dataclass(frozen=True)
class Message:
    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    # Only user messages carry images; a backend without vision rejects them.
    images: tuple[Image, ...] = ()


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    # Tokens the model spent thinking before it answered (ADR-0056): from the server's usage
    # details when it reports them, else estimated from the thinking SPA removed. The thinking
    # text itself is never returned.
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class Timings:
    """Engine-reported speed for one request (llama.cpp ``timings``), when available.

    ``prompt_s`` is the time to process the prompt, which approximates the time to the first
    token for a non-streaming request.
    """

    prompt_s: float | None = None
    prompt_tokens_per_s: float | None = None
    generation_tokens_per_s: float | None = None


@dataclass(frozen=True)
class ModelResponse:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = field(default_factory=Usage)
    latency_s: float = 0.0
    finish_reason: str | None = None
    timings: Timings | None = None

    @classmethod
    def of_text(cls, text: str) -> ModelResponse:
        return cls(text=text, finish_reason="stop")

    @classmethod
    def of_call(cls, name: str, arguments: dict[str, Any]) -> ModelResponse:
        return cls(
            tool_calls=(ToolCall(name=name, arguments=arguments),), finish_reason="tool_calls"
        )


@dataclass(frozen=True)
class GenerationConfig:
    max_tokens: int = 512
    temperature: float = 0.0
    seed: int | None = 0
    # Per-request thinking (ADR-0056). None leaves the server's own default alone and sends
    # nothing; True or False asks a backend that ``supports_thinking`` to turn it on or off.
    thinking: bool | None = None
    # Extra tokens a thinking reply may spend on its thinking, on top of ``max_tokens``. A
    # backend adds them to the reply's room; nothing else is sent for it.
    reasoning_budget: int | None = None


@dataclass(frozen=True)
class BackendInfo:
    """Describes what produced a response; recorded with every evaluation run (ADR-0015)."""

    backend: str
    model: str
    engine: str | None = None
    engine_version: str | None = None
    quantization: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
