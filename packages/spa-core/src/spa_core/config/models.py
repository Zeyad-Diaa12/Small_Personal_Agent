"""Local and cloud model configuration dataclasses (ADR-0024, ADR-0030, ADR-0033, ADR-0043)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

COMPACT_MIN = 2048  # the lowest compaction point (ADR-0028)

# Cloud models (ADR-0043): where the model runs when not on this computer.
CLOUD_PROVIDERS = {"openrouter": "OpenRouter", "chatgpt": "ChatGPT"}
CHATGPT_CONTEXT = 128000  # OpenAI publishes no context size for the plan's models
CLOUD_CONTEXT = 32768  # an OpenRouter model whose list entry gave none
CLOUD_MAX_TOKENS = 8192  # room kept for the answer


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
    # The GPU llama-server uses, as it names it (e.g. "Vulkan1"); empty lets it choose.
    device: str = ""
    # KV cache type (ADR-0033): f16, or q8_0 for about half the memory.
    cache_type: str = "f16"
    # Use an already running OpenAI-compatible server on loopback instead of starting one.
    external_url: str = ""
    # Prompt size, in tokens, past which older turns are summarized (ADR-0028); 0 = automatic.
    compact_at: int = 0
    # Per model, by alias (ADR-0030): whether it may see screenshots, and its vision projector
    # (an mmproj file). Each model keeps its own choice when the user switches models.
    vision: dict[str, bool] = field(default_factory=dict)
    projectors: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.context = max(2048, min(int(self.context), 262144))
        self.max_tokens = max(128, min(int(self.max_tokens), self.context - 512))
        self.gpu_layers = max(0, min(int(self.gpu_layers), 999))
        self.threads = None if self.threads is None else max(1, min(int(self.threads), 256))
        ok = isinstance(self.device, str) and re.fullmatch(r"[A-Za-z]{1,16}\d{0,3}", self.device)
        self.device = self.device if ok else ""
        self.cache_type = self.cache_type if self.cache_type in ("f16", "q8_0") else "f16"
        try:
            at = int(self.compact_at)
        except (TypeError, ValueError):
            at = 0
        top = max(COMPACT_MIN, int(self.context) - int(self.max_tokens) - 384)
        self.compact_at = 0 if at <= 0 else max(COMPACT_MIN, min(at, top))
        vision = self.vision if isinstance(self.vision, dict) else {}
        self.vision = {str(k): True for k, v in vision.items() if v is True}
        paths = self.projectors if isinstance(self.projectors, dict) else {}
        self.projectors = {str(k): v for k, v in paths.items() if isinstance(v, str) and v}

    def vision_on(self) -> bool:
        """The user turned vision on for the model in use."""
        return self.vision.get(self.alias) is True

    def projector(self) -> str:
        return self.projectors.get(self.alias, "")

    def model_folder(self) -> Path | None:
        """The folder of the model file, where its projector goes too."""
        folder = Path(self.gguf_path).parent if self.gguf_path else None
        return folder if folder and folder.is_dir() else None

    def sees_images(self) -> bool:
        """Vision is on and the model can use it: its projector is on disk (or external server)."""
        if not self.vision_on():
            return False
        return bool(self.external_url) or bool(
            self.projector() and Path(self.projector()).is_file()
        )

    def server_config(self) -> dict[str, Any]:
        """What llama-server is started with: a change here needs a restart."""
        data = asdict(self)
        for key in ("vision", "projectors", "compact_at"):
            data.pop(key)
        return data | {"mmproj": self.projector() if self.sees_images() else ""}


@dataclass
class CloudSettings:
    """A cloud model the user chose (ADR-0043). Keys and sign-ins live in the secret store."""

    provider: str = ""  # "" = the model on this computer; else a CLOUD_PROVIDERS key
    openrouter_model: str = ""
    openrouter_context: int = 0  # from OpenRouter's model list
    chatgpt_model: str = ""
    # Per provider: whether screenshots and other images may go to it (off by default).
    images: dict[str, bool] = field(default_factory=dict)
    # OpenRouter: only providers that keep no data (``provider.zdr``).
    zdr: bool = True

    def __post_init__(self) -> None:
        if self.provider not in CLOUD_PROVIDERS:
            self.provider = ""
        self.openrouter_model = str(self.openrouter_model or "")[:200]
        self.chatgpt_model = str(self.chatgpt_model or "")[:200]
        try:
            self.openrouter_context = max(0, min(int(self.openrouter_context), 4_000_000))
        except (TypeError, ValueError):
            self.openrouter_context = 0
        images = self.images if isinstance(self.images, dict) else {}
        self.images = {k: True for k, v in images.items() if k in CLOUD_PROVIDERS and v is True}
        self.zdr = self.zdr is not False

    def model_name(self) -> str:
        return self.openrouter_model if self.provider == "openrouter" else self.chatgpt_model

    def context(self) -> int:
        if self.provider == "chatgpt":
            return CHATGPT_CONTEXT
        return self.openrouter_context or CLOUD_CONTEXT

    def label(self) -> str:
        """What the chat, the menu and approval cards show: "Cloud · OpenRouter · a/b"."""
        return f"Cloud · {CLOUD_PROVIDERS[self.provider]} · {self.model_name()}"
