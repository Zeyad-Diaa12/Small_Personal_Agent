"""A deterministic, model-free backend for tests and harness development."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from spa_model.backend import BackendError
from spa_model.types import BackendInfo, GenerationConfig, Message, ModelResponse, ToolSpec

Responder = Callable[[Sequence[Message], Sequence[ToolSpec]], ModelResponse]


class ScriptedBackend:
    """Returns responses from a function or from a fixed list, in order.

    ``configs`` keeps the ``GenerationConfig`` of every call, so tests can check what a caller
    asked for (thinking, room); ``supports_thinking`` plays a model that can think on request
    (ADR-0056)."""

    def __init__(
        self,
        script: Responder | Sequence[ModelResponse],
        name: str = "scripted",
        *,
        supports_thinking: bool = False,
    ) -> None:
        self._name = name
        self.supports_thinking = supports_thinking
        self.configs: list[GenerationConfig] = []
        if callable(script):
            self._responder: Responder | None = script
            self._queue: list[ModelResponse] = []
        else:
            self._responder = None
            self._queue = list(script)

    def info(self) -> BackendInfo:
        return BackendInfo(backend="scripted", model=self._name)

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        config: GenerationConfig,
    ) -> ModelResponse:
        self.configs.append(config)
        if self._responder is not None:
            return self._responder(messages, tools)
        if not self._queue:
            raise BackendError("ScriptedBackend has no responses left")
        return self._queue.pop(0)
