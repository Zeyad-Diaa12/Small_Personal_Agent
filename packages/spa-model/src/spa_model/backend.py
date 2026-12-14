"""The protocol every model backend implements."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from spa_model.types import BackendInfo, GenerationConfig, Message, ModelResponse, ToolSpec


class BackendError(RuntimeError):
    """Raised when a backend cannot produce a response (connection, protocol or server error)."""


class Stopped(BackendError):
    """The call was ended on purpose (Stop or the kill switch) before the model answered."""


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
        """Produce one assistant turn: text and/or tool calls.

        A backend may also offer ``abort()``: it ends the calls in flight from another thread,
        and each of them raises ``Stopped`` (Stop and the kill switch use it)."""
        ...
