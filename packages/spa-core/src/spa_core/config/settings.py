"""The user's settings (ADR-0024 §4) as typed, validated dataclasses.

Settings are only changed by the user, through the companion's settings screen or by editing
``config.json``; nothing the model reads can change them (ADR-0012 §7).
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlsplit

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


MCP_AUTH = ("none", "oauth")
_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,64}")
_SERVER_ID = re.compile(r"[A-Za-z0-9-]{1,40}")
MAX_SECRET_KEYS = 20
_SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_SKILLS_ON = 100


@dataclass
class McpServerSettings:
    """One of the user's MCP servers (ADR-0011, ADR-0031): a program SPA starts (stdio) or a
    streamable-HTTP URL, on this computer or remote. Secret values (environment variables,
    headers, sign-in tokens) are never kept here, only their names: the values live in the
    secret store under the server's ``id``, which stays the same when the server is renamed."""

    name: str
    command: str = ""  # stdio server: the program to run
    args: list[str] = field(default_factory=list)
    url: str = ""  # or a streamable-HTTP server: loopback may use http, remote needs https
    enabled: bool = True
    # Whether Auto mode may run this server's tools whose risk is not set (ADR-0027).
    trusted_for_auto: bool = False
    id: str = ""
    # Names of the environment variables (stdio) and headers (HTTP) the server gets.
    env_keys: list[str] = field(default_factory=list)
    header_keys: list[str] = field(default_factory=list)
    auth: str = "none"  # or "oauth": the user signs in through the browser

    def __post_init__(self) -> None:
        self.trusted_for_auto = self.trusted_for_auto is True
        self.enabled = self.enabled is not False
        if not (isinstance(self.id, str) and _SERVER_ID.fullmatch(self.id)):
            # A server from an older config: an id that stays the same from its name.
            self.id = "s-" + hashlib.sha256(str(self.name).encode()).hexdigest()[:12]
        self.env_keys = _names(self.env_keys, _ENV_KEY)[:MAX_SECRET_KEYS]
        self.header_keys = _names(self.header_keys, _HEADER_NAME, fold=True)[:MAX_SECRET_KEYS]
        if self.auth not in MCP_AUTH:
            self.auth = "none"

    def identity(self) -> str:
        """A change in the destination or command invalidates trust."""
        encoded = json.dumps([self.id, self.command, self.args, self.url, self.auth]).encode()
        return hashlib.sha256(encoded).hexdigest()[:24]

    def is_remote(self) -> bool:
        return bool(self.url) and not self.command and not is_loopback_url(self.url)

    def host(self) -> str:
        return url_host(self.url) if self.url and not self.command else ""


MAX_SECRET = 8192


def secret_key_problem(kind: str, key: str, value: str) -> str | None:
    """Why this environment variable or header can't be saved, or None."""
    if kind not in ("env", "header"):
        return "unknown kind of secret"
    if not (_ENV_KEY if kind == "env" else _HEADER_NAME).fullmatch(key):
        return f"'{key[:40]}' is not a valid {'variable' if kind == 'env' else 'header'} name"
    if not value or len(value) > MAX_SECRET or any(c in value for c in "\r\n\0"):
        return "the value must be one line of at most 8192 characters"
    return None


def _names(values: Any, pattern: re.Pattern[str], *, fold: bool = False) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values if isinstance(values, list | tuple) else []:
        if isinstance(v, str) and pattern.fullmatch(v.strip()):
            key = v.strip()
            if (key.lower() if fold else key) not in seen:
                seen.add(key.lower() if fold else key)
                out.append(key)
    return out[:MAX_SKILLS_ON]


def url_host(url: str) -> str:
    try:
        return (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return ""


def is_loopback_url(url: str) -> bool:
    """Whether the URL points at this computer (localhost, 127.0.0.0/8, ::1)."""
    host = url_host(url)
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def mcp_url_problem(url: str) -> str | None:
    """Why SPA won't connect to this MCP server URL, or None (ADR-0031). This computer may use
    http; any other host, a home network too, must use https. A user name or password in the
    URL is refused: secrets go to the secret store, not to config.json."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "this is not a valid URL"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "use an http:// or https:// address"
    if parts.username is not None or parts.password is not None:
        return "don't put a user name or password in the URL; add them as headers instead"
    if parts.scheme == "http" and not is_loopback_url(url):
        return f"{parts.hostname} is not this computer, so its address must start with https://"
    return None


# How approvals work (ADR-0027): "manual" asks according to risk; "auto" runs everything
# except code execution and payments without asking.
APPROVAL_MODES = ("manual", "auto")
# Steps one task may take (ADR-0016 note, 2026-12-06): 12 cut real research short, so the limit
# is now a ceiling, and loops end on repeats and failures instead. A saved 12, the old default
# that every copy wrote to config.json, becomes the new default.
OLD_DEFAULT_STEPS, DEFAULT_STEPS, MAX_STEPS = 12, 60, 200
BROWSERS = ("auto", "edge", "chrome", "brave")  # ADR-0042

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
    "hat", "crown", "bandana", "cat_ears", "bow", "flower", "headphones", "glasses", "earrings",
    "scarf", "bowtie", "necklace", "cape", "backpack", "wings",
)  # fmt: skip
# Worn on the same spot: only one of each group at a time.
EXCLUSIVE_ACCESSORIES = (
    ("hat", "crown", "bandana", "cat_ears"),
    ("scarf", "bowtie", "necklace"),
)
# The bed of the sleep scene (2026-12-06): a headboard, a quilt pattern, four colours, any
# decorations and one night effect around it.
BED_STYLES = ("planks", "arch", "spindles", "cozy", "castle", "canopy", "cloud")
QUILT_PATTERNS = ("diamonds", "stripes", "checks", "dots", "stars", "plain")
BED_COLORS = ("bed_frame", "quilt", "quilt_pattern", "pillow")
BED_DECOR = ("lights", "bunting", "mobile", "teddy")
BED_EFFECTS = ("none", "fireflies", "stars", "snow")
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


MAX_USER_SITES = 200
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")


def clean_sites(sites: Any) -> list[str]:
    """The user's sites, from a hand-edited file too: lower-case host names (an address is cut
    to its host), unique, at most 200."""
    out: list[str] = []
    for s in sites if isinstance(sites, list | tuple) else []:
        if not isinstance(s, str):
            continue
        text = s.strip().lower()
        host = urlparse(text if "://" in text else f"https://{text}").hostname or ""
        host = host.removeprefix("www.").rstrip(".")
        if host and _HOST.fullmatch(host) and host not in out:
            out.append(host)
    return out[:MAX_USER_SITES]


def _hex(value: Any) -> str | None:
    value = str(value).strip().lower()
    return value if _HEX.fullmatch(value) else None


def _slot_colors(colors: Any, slots: tuple[str, ...]) -> dict[str, str]:
    """Valid "#rrggbb" colours of known slots, in the slots' order; the rest is dropped."""
    given = colors if isinstance(colors, dict) else {}
    return {s: c for s in slots if s in given and (c := _hex(given[s])) is not None}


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
    bed_style: str = "planks"
    quilt_pattern: str = "diamonds"
    # Bed colour slot -> its colour; a slot not listed keeps the art's default colour.
    bed_colors: dict[str, str] = field(default_factory=dict)
    bed_decor: list[str] = field(default_factory=list)  # any of BED_DECOR
    bed_effect: str = "none"  # one of BED_EFFECTS, around the bed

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
    # How solid the character is, in percent (2026-12-06); it turns solid under the mouse.
    opacity: int = 100
    # How often it says something of its own when clicked, carried or left alone: "off",
    # "sometimes" or "often". Never about work it is not doing (ADR-0021 note).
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


# Cloud models (ADR-0043): where the model runs when not on this computer.
CLOUD_PROVIDERS = {"openrouter": "OpenRouter", "chatgpt": "ChatGPT"}
CHATGPT_CONTEXT = 128000  # OpenAI publishes no context size for the plan's models
CLOUD_CONTEXT = 32768  # an OpenRouter model whose list entry gave none
CLOUD_MAX_TOKENS = 8192  # room kept for the answer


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


@dataclass
class Settings:
    model: ModelSettings = field(default_factory=ModelSettings)
    # A cloud model instead of the local one, when the user chose it (ADR-0043).
    cloud: CloudSettings = field(default_factory=CloudSettings)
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
    # Whether SPA may bring a window forward for a moment when a control ignores background
    # input, such as the tabs of older Windows apps (ADR-0038).
    computer_foreground: bool = True
    # Apps the user says keep what is typed into them on this computer, besides SPA's own
    # list (ADR-0027 note): typing into them never counts as sending data off.
    local_apps: list[str] = field(default_factory=list)
    # Browser use in SPA's own browser window (ADR-0040); off until the user turns it on.
    browser_use: bool = False
    # Which browser SPA drives, always with SPA's own profile (ADR-0042): "auto" (Edge, else
    # Chrome), "edge", "chrome" or "brave".
    browser: str = "auto"
    # Sites the user uses themselves in SPA's browser (ADR-0040 §2); their pages count as the
    # user's own data (ADR-0041).
    user_sites: list[str] = field(default_factory=list)
    # Skills the user turned on (ADR-0032); imported skills start off.
    enabled_skills: list[str] = field(default_factory=list)
    # Manual or Auto approvals (ADR-0027); only the user changes it.
    approval_mode: str = "manual"
    # A ceiling for one task, not a working budget: loops are stopped by what repeats or keeps
    # failing (ADR-0016 note, 2026-12-06), so research can run long.
    max_steps: int = DEFAULT_STEPS
    # While paused, SPA neither saves nor uses facts; the profile is still used (ADR-0036).
    memory_paused: bool = False
    # Moved into the profile in memory.db (ADR-0036); read once at start to move it there.
    user_name: str = ""

    def __post_init__(self) -> None:
        self.max_steps = max(1, min(int(self.max_steps), MAX_STEPS))
        self.memory_paused = self.memory_paused is True
        self.computer_use = self.computer_use is True
        self.computer_foreground = self.computer_foreground is not False
        self.local_apps = clean_app_names(self.local_apps)
        self.browser_use = self.browser_use is True
        if self.browser not in BROWSERS:
            self.browser = "auto"
        self.user_sites = clean_sites(self.user_sites)
        self.enabled_skills = _names(self.enabled_skills, _SKILL_NAME)[:MAX_SKILLS_ON]
        if self.approval_mode not in APPROVAL_MODES:
            self.approval_mode = "manual"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def for_agent(self) -> Settings:
        """The settings the agent works with: with a cloud model in use, its name, context and
        image choice stand in for the local model's (ADR-0043). The saved settings keep the
        local model as it was."""
        c = self.cloud
        if not c.provider:
            return self
        name = c.model_name()
        view = replace(
            self.model, alias=name, context=c.context(), max_tokens=CLOUD_MAX_TOKENS,
            compact_at=0, external_url=f"cloud:{c.provider}",
            vision={name: True} if c.images.get(c.provider) else {}, projectors={},
        )  # fmt: skip
        return replace(self, model=view)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        model = ModelSettings(**_known(ModelSettings, data.get("model", {})))
        cloud = CloudSettings(**_known(CloudSettings, data.get("cloud", {})))
        companion = CompanionSettings(**_known(CompanionSettings, data.get("companion", {})))
        servers = [
            McpServerSettings(**_known(McpServerSettings, s)) for s in data.get("mcp_servers", [])
        ]
        rest = _known(cls, data)
        if rest.get("max_steps") == OLD_DEFAULT_STEPS:  # the old default, saved by every copy
            rest["max_steps"] = DEFAULT_STEPS
        rest.pop("model", None)
        rest.pop("mcp_servers", None)
        rest.pop("companion", None)
        rest.pop("cloud", None)
        return cls(model=model, cloud=cloud, companion=companion, mcp_servers=servers, **rest)


def _known(cls: type, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Invalid settings object.")
    names = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
    return {k: v for k, v in data.items() if k in names}
