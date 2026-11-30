"""A deterministic, model-free backend for tests and harness development."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from spa_model.backend import BackendError
from spa_model.types import BackendInfo, GenerationConfig, Message, ModelResponse, ToolSpec

Responder = Callable[[Sequence[Message], Sequence[ToolSpec]], ModelResponse]


class ScriptedBackend:
    """Returns responses from a function or from a fixed list, in order."""

    def __init__(self, script: Responder | Sequence[ModelResponse], name: str = "scripted") -> None:
        self._name = name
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
        if self._responder is not None:
            return self._responder(messages, tools)
        if not self._queue:
            raise BackendError("ScriptedBackend has no responses left")
        return self._queue.pop(0)
