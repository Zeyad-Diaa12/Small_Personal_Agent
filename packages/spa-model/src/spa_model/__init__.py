"""SPA model interface: types, backend protocol and backends."""

from spa_model.backend import BackendError, ModelBackend, Stopped
from spa_model.markup import has_tool_markup, strip_tool_markup
from spa_model.openai_compat import OpenAICompatBackend
from spa_model.responses import ResponsesBackend, ResponsesError
from spa_model.scripted import ScriptedBackend
from spa_model.types import (
    BackendInfo,
    GenerationConfig,
    Image,
    Message,
    ModelResponse,
    Timings,
    ToolCall,
    ToolSpec,
    Usage,
)

__all__ = [
    "BackendError",
    "BackendInfo",
    "GenerationConfig",
    "Image",
    "Message",
    "ModelBackend",
    "ModelResponse",
    "OpenAICompatBackend",
    "ResponsesBackend",
    "ResponsesError",
    "ScriptedBackend",
    "Stopped",
    "Timings",
    "ToolCall",
    "ToolSpec",
    "Usage",
    "has_tool_markup",
    "strip_tool_markup",
]

__version__ = "0.1.0"
