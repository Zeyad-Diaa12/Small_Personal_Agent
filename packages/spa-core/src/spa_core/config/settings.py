"""The user's settings (ADR-0024 §4) as typed, validated dataclasses.

Settings are only changed by the user, through the companion's settings screen or by editing
``config.json``; nothing the model reads can change them (ADR-0012 §7).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ModelSettings:
    """A local GGUF model run by llama-server (ADR-0024 §2)."""

    alias: str = "qwen3.5-4b"
    gguf_path: str = ""
    llama_server: str = ""
    gpu_layers: int = 99
    context: int = 16384
    threads: int | None = None
    reasoning: bool = False
    max_tokens: int = 1024
    # Use an already running OpenAI-compatible server on loopback instead of starting one.
    external_url: str = ""


@dataclass
class McpServerSettings:
    name: str
    command: str = ""  # stdio server: the program to run
    args: list[str] = field(default_factory=list)
    url: str = ""  # or a streamable-HTTP server on loopback
    enabled: bool = True


SLEEP_CORNERS = ("bottom-right", "bottom-left", "top-right", "top-left", "stay")


@dataclass
class CompanionSettings:
    """How the desktop companion behaves. Presentation only: none of this changes what the
    agent may do."""

    # Minutes without the user touching SPA (and no task running) before the character goes
    # to sleep; 0 = never.
    sleep_after_minutes: int = 5
    # Where it goes to sleep: a corner of the screen's work area, or "stay" where it is.
    sleep_corner: str = "bottom-right"
    scale: int = 3  # x2 or x3 (ADR-0023)

    def __post_init__(self) -> None:
        self.sleep_after_minutes = max(0, min(int(self.sleep_after_minutes), 240))
        if self.sleep_corner not in SLEEP_CORNERS:
            self.sleep_corner = "bottom-right"
        self.scale = 2 if int(self.scale) == 2 else 3


@dataclass
class Settings:
    model: ModelSettings = field(default_factory=ModelSettings)
    companion: CompanionSettings = field(default_factory=CompanionSettings)
    # Folders where reversible changes run without asking (ADR-0012 §3).
    allowed_folders: list[str] = field(default_factory=list)
    # Built-in tools the user turned off.
    disabled_tools: list[str] = field(default_factory=list)
    # The user's risk overrides, "tool name" -> risk (ADR-0011 §2).
    risk_overrides: dict[str, str] = field(default_factory=dict)
    # Tools the user chose "always allow" for (never destructive ones, ADR-0012 §2).
    always_allow: list[str] = field(default_factory=list)
    mcp_servers: list[McpServerSettings] = field(default_factory=list)
    # Computer use through cua-driver (ADR-0026); off until the user turns it on.
    computer_use: bool = False
    max_steps: int = 12
    user_name: str = ""

    def __post_init__(self) -> None:
        self.computer_use = self.computer_use is True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        model = ModelSettings(**_known(ModelSettings, data.get("model", {})))
        companion = CompanionSettings(**_known(CompanionSettings, data.get("companion", {})))
        servers = [
            McpServerSettings(**_known(McpServerSettings, s)) for s in data.get("mcp_servers", [])
        ]
        rest = _known(cls, data)
        rest.pop("model", None)
        rest.pop("mcp_servers", None)
        rest.pop("companion", None)
        return cls(model=model, companion=companion, mcp_servers=servers, **rest)


def _known(cls: type, data: dict[str, Any]) -> dict[str, Any]:
    names = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
    return {k: v for k, v in data.items() if k in names}
