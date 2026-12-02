"""The user's settings (ADR-0024 §4) as typed, validated dataclasses.

Settings are only changed by the user, through the companion's settings screen or by editing
``config.json``; nothing the model reads can change them (ADR-0012 §7).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

COMPACT_MIN = 2048  # the lowest compaction point (ADR-0028)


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
    # Prompt size, in tokens, past which older turns are summarized (ADR-0028); 0 = automatic.
    compact_at: int = 0
    # Per model, by alias (ADR-0030): whether it may see screenshots, and its vision projector
    # (an mmproj file). Each model keeps its own choice when the user switches models.
    vision: dict[str, bool] = field(default_factory=dict)
    projectors: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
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
        """Vision is on and the model can use it: its projector is on disk (or the user runs
        their own server, which SPA cannot check)."""
        if not self.vision_on():
            return False
        return bool(self.external_url) or bool(
            self.projector() and Path(self.projector()).is_file()
        )

    def server_config(self) -> dict[str, Any]:
        """What llama-server is started with: a change here needs a restart, other changes
        (another model's vision, the summarizing point) do not."""
        data = asdict(self)
        for key in ("vision", "projectors", "compact_at"):
            data.pop(key)
        return data | {"mmproj": self.projector() if self.sees_images() else ""}


@dataclass
class McpServerSettings:
    name: str
    command: str = ""  # stdio server: the program to run
    args: list[str] = field(default_factory=list)
    url: str = ""  # or a streamable-HTTP server on loopback
    enabled: bool = True
    # Whether Auto mode may run this server's tools whose risk is not set (ADR-0027).
    trusted_for_auto: bool = False

    def __post_init__(self) -> None:
        self.trusted_for_auto = self.trusted_for_auto is True


# How approvals work (ADR-0027): "manual" asks according to risk; "auto" runs everything
# except code execution and payments without asking.
APPROVAL_MODES = ("manual", "auto")

SLEEP_CORNERS = ("bottom-right", "bottom-left", "top-right", "top-left", "stay")

# The character's looks (ADR-0021 note, 2026-12-02). These lists match the variant sheets the
# art generator writes (``companion/assets/sprites/spa-appearance.json``; a test checks it).
HAIRSTYLES = ("tousled", "neat", "bob", "spiky", "ponytail", "long", "buzz", "curly")
OUTFIT_STYLES = ("hoodie", "tshirt", "cardigan", "jacket")
EYE_SHAPES = ("round", "sleepy", "sparkle")
BROWS = ("none", "soft", "bold")
ACCESSORIES = (
    "hat", "crown", "bandana", "bow", "headphones", "glasses", "earrings", "scarf", "cape",
    "backpack",
)  # fmt: skip
# Worn on the same spot: only one of each group at a time.
EXCLUSIVE_ACCESSORIES = (("hat", "crown", "bandana"),)
# The single accessory colour of the first preview; moved onto each accessory when loaded.
_OLD_ACCESSORY_DEFAULT = "#4660a0"
_HEX = re.compile(r"#[0-9a-f]{6}")
_APP_NAME = re.compile(r"[\w .+-]{1,64}")
MAX_LOCAL_APPS = 50


def app_key(name: str) -> str:
    """An app as SPA compares it: lower case, without folders or ``.exe``."""
    base = name.strip().lower().replace("/", "\\").rsplit("\\", 1)[-1]
    return base.removesuffix(".exe").strip()


def clean_app_names(names: Any) -> list[str]:
    """The user's list of local apps, from a hand-edited file too: unique names, at most 50."""
    out: list[str] = []
    for n in names if isinstance(names, list | tuple) else []:
        key = app_key(n) if isinstance(n, str) else ""
        if key and _APP_NAME.fullmatch(key) and key not in out:
            out.append(key)
    return out[:MAX_LOCAL_APPS]


def _hex(value: Any) -> str | None:
    value = str(value).strip().lower()
    return value if _HEX.fullmatch(value) else None


@dataclass
class Appearance:
    """What the character looks like. Presentation only. Colours are "#rrggbb"; anything
    invalid falls back to the default, so a hand-edited file can never break the companion."""

    hairstyle: str = "tousled"
    outfit_style: str = "hoodie"
    accessories: list[str] = field(default_factory=list)
    # Face options: the shape of open eyes, brows, blush, freckles and a beard.
    eye_shape: str = "round"
    brows: str = "none"
    blush: bool = True
    freckles: bool = False
    beard: bool = False
    skin: str = "#f6cfa8"
    hair: str = "#8b4a2b"
    eyes: str = "#2b1d1c"
    outfit: str = "#f1e8d6"
    trim: str = "#3d3a4a"
    pants: str = "#34313f"
    shoes: str = "#f5f3ee"
    beard_color: str = ""  # "" = the hair's colour
    # Accessory -> its colour; an accessory not listed keeps the art's default colour.
    accessory_colors: dict[str, str] = field(default_factory=dict)

    COLORS = ("skin", "hair", "eyes", "outfit", "trim", "pants", "shoes")

    def __post_init__(self) -> None:
        defaults = Appearance.__dataclass_fields__
        if self.hairstyle not in HAIRSTYLES:
            self.hairstyle = "tousled"
        if self.outfit_style not in OUTFIT_STYLES:
            self.outfit_style = "hoodie"
        if self.eye_shape not in EYE_SHAPES:
            self.eye_shape = "round"
        if self.brows not in BROWS:
            self.brows = "none"
        for name in ("blush", "freckles", "beard"):
            if not isinstance(getattr(self, name), bool):
                setattr(self, name, defaults[name].default)
        chosen = set(self.accessories) if isinstance(self.accessories, list | tuple) else set()
        for group in EXCLUSIVE_ACCESSORIES:  # keep the first of a group, in ACCESSORIES order
            worn = [a for a in ACCESSORIES if a in chosen and a in group]
            chosen -= set(worn[1:])
        self.accessories = [a for a in ACCESSORIES if a in chosen]
        for name in self.COLORS:
            setattr(self, name, _hex(getattr(self, name)) or defaults[name].default)
        self.beard_color = _hex(self.beard_color) or ""
        colors = self.accessory_colors if isinstance(self.accessory_colors, dict) else {}
        self.accessory_colors = {
            a: c for a in ACCESSORIES if a in colors and (c := _hex(colors[a])) is not None
        }

    @classmethod
    def from_dict(cls, data: Any) -> Appearance:
        if not isinstance(data, dict):
            return cls()
        known = _known(cls, data)
        # The first preview had one colour for every accessory: give it to each of them.
        old = _hex(data.get("accessory", ""))
        if old and old != _OLD_ACCESSORY_DEFAULT and "accessory_colors" not in data:
            known["accessory_colors"] = dict.fromkeys(ACCESSORIES, old)
        return cls(**known)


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
    appearance: Appearance = field(default_factory=Appearance)

    def __post_init__(self) -> None:
        if not isinstance(self.appearance, Appearance):
            self.appearance = Appearance.from_dict(self.appearance)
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
    # Apps the user says keep what is typed into them on this computer, besides SPA's own
    # list (ADR-0027 note): typing into them never counts as sending data off.
    local_apps: list[str] = field(default_factory=list)
    # Manual or Auto approvals (ADR-0027); only the user changes it.
    approval_mode: str = "manual"
    max_steps: int = 12
    user_name: str = ""

    def __post_init__(self) -> None:
        self.computer_use = self.computer_use is True
        self.local_apps = clean_app_names(self.local_apps)
        if self.approval_mode not in APPROVAL_MODES:
            self.approval_mode = "manual"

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
