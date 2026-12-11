"""Companion presentation, appearance and shortcut settings (ADR-0021, ADR-0023, ADR-0059,
ADR-0062)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

SLEEP_CORNERS = ("bottom-right", "bottom-left", "top-right", "top-left", "stay")
CHATTER = ("off", "sometimes", "often")
MIN_OPACITY = 30  # never so faint that it is lost on the desktop

log = logging.getLogger("spa.config")

# SPA's keys (ADR-0062). Keys that work anywhere on the PC ("global") and keys inside SPA.
# The companion's Rust `shortcuts::check` holds the full rule set; this checks only the
# structure and must accept everything the companion accepts.
SHORTCUT_DEFAULTS = {
    "summon": "Ctrl+Alt+Space",
    "stop_all": "Ctrl+Alt+Shift+K",
    "search_settings": "Ctrl+K",
    "close_panel": "Esc",
    "complete_command": "Tab",
}
GLOBAL_SHORTCUTS = ("summon", "stop_all")
SEND_WITH = ("enter", "ctrl_enter")
# On load, the first of two actions with the same key keeps it.
_SHORTCUT_PRIORITY = ("stop_all", "summon", "search_settings", "close_panel", "complete_command")
_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift")
_MODIFIERS = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift"}
_F_KEYS = tuple(f"F{n}" for n in range(1, 25))
_KEYS = {
    k.lower(): k
    for k in (
        "Space", "Enter", "Esc", "Tab", "Backspace", "Delete", "Insert", "Home", "End", "PageUp",
        "PageDown", "Up", "Down", "Left", "Right", "Backquote", "Minus", "Equal", "BracketLeft",
        "BracketRight", "Backslash", "Semicolon", "Quote", "Comma", "Period", "Slash", *_F_KEYS,
    )
}  # fmt: skip
_KEYS.update({c.lower(): c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})
_KEYS.update({f"key{c.lower()}": c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"})
_KEYS.update({f"digit{d}": d for d in "0123456789"})
_KEYS.update({
    "escape": "Esc", "arrowup": "Up", "arrowdown": "Down", "arrowleft": "Left",
    "arrowright": "Right", "del": "Delete", "return": "Enter",
})  # fmt: skip
_APP = re.compile(r"[\w .+-]{1,64}")
MAX_EXCLUDED_APPS = 50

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


def clean_combo(action: str, value: Any) -> str:
    """One action's key in the stored form (``Ctrl+Alt+Space``, ``Esc``); ``""`` is not set.

    Structure only (ADR-0062): modifiers from Ctrl, Alt and Shift without repeats, then one
    key. Keys that work anywhere need two modifiers; keys inside SPA need one, or an F-key.
    An action's own default always passes. Raises ``ValueError`` when the value doesn't fit."""
    invalid = ValueError(f"Invalid shortcut for {action}.")
    default = SHORTCUT_DEFAULTS.get(action)
    if default is None or not isinstance(value, str):
        raise invalid
    raw = value.strip()
    if not raw:
        if action == "stop_all":
            raise invalid
        return ""
    *mod_names, key_name = (p.strip() for p in raw.split("+"))
    mods = [_MODIFIERS.get(m.lower()) for m in mod_names]
    key = _KEYS.get(key_name.lower())
    if key is None or None in mods or len(set(mods)) != len(mods):
        raise invalid
    ordered = sorted((m for m in mods if m is not None), key=_MODIFIER_ORDER.index)
    combo = "+".join([*ordered, key])
    if combo == default:
        return combo
    if action in GLOBAL_SHORTCUTS:
        if len(ordered) < 2:
            raise invalid
    elif not ordered and key not in _F_KEYS:
        raise invalid
    return combo


def check_shortcuts(data: Any) -> None:
    """Refuse a ``shortcuts`` object with an invalid key or two actions on one key (used when
    the user changes settings; loading falls back to the defaults instead)."""
    if not isinstance(data, dict):
        raise ValueError("Invalid shortcuts.")
    unknown = sorted(set(data) - {*SHORTCUT_DEFAULTS, "send_with"})
    if unknown:
        raise ValueError(f"Invalid shortcut for {unknown[0]}.")
    taken: set[str] = set()
    for action in _SHORTCUT_PRIORITY:
        if action not in data:
            continue
        combo = clean_combo(action, data[action])
        if combo in taken:
            raise ValueError(f"Invalid shortcut for {action}.")
        if combo:
            taken.add(combo)
    if "send_with" in data and data["send_with"] not in SEND_WITH:
        raise ValueError("Invalid shortcut for send_with.")


def clean_excluded_apps(names: Any) -> list[str]:
    """Apps whose selection Summon never reads: lower case, without folders or ``.exe``."""
    out: list[str] = []
    for n in names if isinstance(names, list | tuple) else []:
        if not isinstance(n, str):
            continue
        key = n.strip().lower().replace("/", "\\").rsplit("\\", 1)[-1]
        key = key.removesuffix(".exe").strip()
        if key and _APP.fullmatch(key) and key not in out:
            out.append(key)
    return out[:MAX_EXCLUDED_APPS]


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
class ShortcutSettings:
    """SPA's keys (ADR-0062). ``""`` means not set, which Stop everything never is."""

    summon: str = SHORTCUT_DEFAULTS["summon"]
    stop_all: str = SHORTCUT_DEFAULTS["stop_all"]
    search_settings: str = SHORTCUT_DEFAULTS["search_settings"]
    close_panel: str = SHORTCUT_DEFAULTS["close_panel"]
    complete_command: str = SHORTCUT_DEFAULTS["complete_command"]
    send_with: str = "enter"

    def __post_init__(self) -> None:
        for action, default in SHORTCUT_DEFAULTS.items():
            try:
                setattr(self, action, clean_combo(action, getattr(self, action)))
            except ValueError:
                log.warning("The shortcut for %s was not valid; using %s.", action, default)
                setattr(self, action, default)
        if self.send_with not in SEND_WITH:
            log.warning("The send key choice was not valid; using Enter.")
            self.send_with = "enter"
        taken: set[str] = set()
        for action in _SHORTCUT_PRIORITY:
            combo = getattr(self, action)
            if combo in taken:
                default = SHORTCUT_DEFAULTS[action]
                combo = "" if default in taken else default
                log.warning("Two actions had the same shortcut; %s now uses %r.", action, combo)
                setattr(self, action, combo)
            if combo:
                taken.add(combo)

    @classmethod
    def from_dict(cls, data: Any) -> ShortcutSettings:
        return cls(**known_fields(cls, data)) if isinstance(data, dict) else cls()


@dataclass
class CompanionSettings:
    """How the desktop companion behaves. Presentation only."""

    sleep_after_minutes: int = 5
    sleep_corner: str = "bottom-right"
    scale: int = 3
    opacity: int = 100
    chatter: str = "sometimes"
    appearance: Appearance = field(default_factory=Appearance)
    # ADR-0062: SPA's keys, the Summon key among them.
    shortcuts: ShortcutSettings = field(default_factory=ShortcutSettings)
    # ADR-0059: whether Summon may read the text selected in another app (off until the user
    # turns it on; never in the apps listed here).
    summon_read_selection: bool = False
    summon_excluded_apps: list[str] = field(default_factory=list)
    # ADR-0059: open the chat when an approval card appears, not only the Control Center.
    open_chat_on_approval: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.shortcuts, ShortcutSettings):
            self.shortcuts = ShortcutSettings.from_dict(self.shortcuts)
        self.summon_read_selection = self.summon_read_selection is True
        self.summon_excluded_apps = clean_excluded_apps(self.summon_excluded_apps)
        self.open_chat_on_approval = self.open_chat_on_approval is True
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

    @classmethod
    def from_dict(cls, data: Any) -> CompanionSettings:
        """Also moves an old ``summon_shortcut`` (ADR-0059) into ``shortcuts.summon``; an old
        value the new rules refuse, like ``Alt+Space``, becomes the default."""
        known = known_fields(cls, data)
        if "shortcuts" not in data and "summon_shortcut" in data:
            old = data["summon_shortcut"]
            known["shortcuts"] = {"summon": "" if old is None else old}
        return cls(**known)
