"""Companion presentation and appearance settings (ADR-0021, ADR-0023)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

SLEEP_CORNERS = ("bottom-right", "bottom-left", "top-right", "top-left", "stay")
CHATTER = ("off", "sometimes", "often")
MIN_OPACITY = 30  # never so faint that it is lost on the desktop

# The character's looks (ADR-0021 note, 2026-12-02). These lists match the variant sheets the
# art generator writes (``companion/assets/sprites/spa-appearance.json``; a test checks it).
HAIRSTYLES = ("tousled", "neat", "bob", "spiky", "ponytail", "long", "buzz", "curly")
OUTFIT_STYLES = ("hoodie", "tshirt", "cardigan", "jacket")
EYE_SHAPES = ("round", "sleepy", "sparkle")
BROWS = ("none", "soft", "bold")
ACCESSORIES = (
    "hat", "cap", "crown", "halo", "bandana", "cat_ears", "bow", "flower", "headphones",
    "glasses", "sunglasses", "earrings", "scarf", "bowtie", "necklace", "cape", "backpack", "wings",
)  # fmt: skip
EXCLUSIVE_ACCESSORIES = (
    ("hat", "cap", "crown", "bandana", "cat_ears"),
    ("glasses", "sunglasses"),
    ("scarf", "bowtie", "necklace"),
)
BED_STYLES = ("planks", "arch", "spindles", "cozy", "castle", "canopy", "cloud")
QUILT_PATTERNS = ("diamonds", "stripes", "checks", "dots", "stars", "plain")
BED_COLORS = ("bed_frame", "quilt", "quilt_pattern", "pillow")
BED_DECOR = ("lights", "bunting", "mobile", "teddy")
BED_EFFECTS = ("none", "fireflies", "stars", "snow")

_OLD_ACCESSORY_DEFAULT = "#4660a0"
_HEX = re.compile(r"#[0-9a-f]{6}")


def known_fields(cls: type, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Invalid settings object.")
    names = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
    return {k: v for k, v in data.items() if k in names}


def _hex(value: Any) -> str | None:
    value = str(value).strip().lower()
    return value if _HEX.fullmatch(value) else None


def _slot_colors(colors: Any, slots: tuple[str, ...]) -> dict[str, str]:
    given = colors if isinstance(colors, dict) else {}
    return {s: c for s in slots if s in given and (c := _hex(given[s])) is not None}


@dataclass
class Appearance:
    """What the character looks like. Presentation only."""

    hairstyle: str = "tousled"
    outfit_style: str = "hoodie"
    accessories: list[str] = field(default_factory=list)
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
    beard_color: str = ""
    accessory_colors: dict[str, str] = field(default_factory=dict)
    bed_style: str = "planks"
    quilt_pattern: str = "diamonds"
    bed_colors: dict[str, str] = field(default_factory=dict)
    bed_decor: list[str] = field(default_factory=list)
    bed_effect: str = "none"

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
        for group in EXCLUSIVE_ACCESSORIES:
            worn = [a for a in ACCESSORIES if a in chosen and a in group]
            chosen -= set(worn[1:])
        self.accessories = [a for a in ACCESSORIES if a in chosen]
        for name in self.COLORS:
            setattr(self, name, _hex(getattr(self, name)) or defaults[name].default)
        self.beard_color = _hex(self.beard_color) or ""
        self.accessory_colors = _slot_colors(self.accessory_colors, ACCESSORIES)
        if self.bed_style not in BED_STYLES:
            self.bed_style = BED_STYLES[0]
        if self.quilt_pattern not in QUILT_PATTERNS:
            self.quilt_pattern = QUILT_PATTERNS[0]
        self.bed_colors = _slot_colors(self.bed_colors, BED_COLORS)
        decor = set(self.bed_decor) if isinstance(self.bed_decor, list | tuple) else set()
        self.bed_decor = [d for d in BED_DECOR if d in decor]
        if self.bed_effect not in BED_EFFECTS:
            self.bed_effect = BED_EFFECTS[0]

    @classmethod
    def from_dict(cls, data: Any) -> Appearance:
        if not isinstance(data, dict):
            return cls()
        known = known_fields(cls, data)
        old = _hex(data.get("accessory", ""))
        if old and old != _OLD_ACCESSORY_DEFAULT and "accessory_colors" not in data:
            known["accessory_colors"] = dict.fromkeys(ACCESSORIES, old)
        return cls(**known)


@dataclass
class CompanionSettings:
    """How the desktop companion behaves. Presentation only."""

    sleep_after_minutes: int = 5
    sleep_corner: str = "bottom-right"
    scale: int = 3
    opacity: int = 100
    chatter: str = "sometimes"
    appearance: Appearance = field(default_factory=Appearance)

    def __post_init__(self) -> None:
        if not isinstance(self.appearance, Appearance):
            self.appearance = Appearance.from_dict(self.appearance)
        self.sleep_after_minutes = max(0, min(int(self.sleep_after_minutes), 240))
        if self.sleep_corner not in SLEEP_CORNERS:
            self.sleep_corner = "bottom-right"
        self.scale = 2 if int(self.scale) == 2 else 3
        try:
            self.opacity = max(MIN_OPACITY, min(int(self.opacity), 100))
        except (TypeError, ValueError):
            self.opacity = 100
        if self.chatter not in CHATTER:
            self.chatter = "sometimes"
