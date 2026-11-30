"""The protocol every model backend implements."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from spa_model.types import BackendInfo, GenerationConfig, Message, ModelResponse, ToolSpec


class BackendError(RuntimeError):
    """Raised when a backend cannot produce a response (connection, protocol or server error)."""


@runtime_checkable
class ModelBackend(Protocol):
    def info(self) -> BackendInfo:
        """Describe the model and engine behind this backend."""
        ...

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        config: GenerationConfig,
    ) -> ModelResponse:
        """Produce one assistant turn: text and/or tool calls."""
        ...
