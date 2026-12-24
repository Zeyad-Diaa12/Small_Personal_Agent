"""The user's settings (ADR-0024 §4) as typed, validated dataclasses.

Settings are only changed by the user, through the companion's settings screen or by editing
``config.json``; nothing the model reads can change them (ADR-0012 §7).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any
from urllib.parse import urlparse

from spa_core.config.companion import (
    ACCESSORIES as ACCESSORIES,
)
from spa_core.config.companion import (
    BED_COLORS as BED_COLORS,
)
from spa_core.config.companion import (
    BED_DECOR as BED_DECOR,
)
from spa_core.config.companion import (
    BED_EFFECTS as BED_EFFECTS,
)
from spa_core.config.companion import (
    BED_STYLES as BED_STYLES,
)
from spa_core.config.companion import (
    BROWS as BROWS,
)
from spa_core.config.companion import (
    CHATTER as CHATTER,
)
from spa_core.config.companion import (
    EXCLUSIVE_ACCESSORIES as EXCLUSIVE_ACCESSORIES,
)
from spa_core.config.companion import (
    EYE_SHAPES as EYE_SHAPES,
)
from spa_core.config.companion import (
    HAIRSTYLES as HAIRSTYLES,
)
from spa_core.config.companion import (
    MIN_OPACITY as MIN_OPACITY,
)
from spa_core.config.companion import (
    OUTFIT_STYLES as OUTFIT_STYLES,
)
from spa_core.config.companion import (
    QUILT_PATTERNS as QUILT_PATTERNS,
)
from spa_core.config.companion import (
    SLEEP_CORNERS as SLEEP_CORNERS,
)
from spa_core.config.companion import (
    Appearance as Appearance,
)
from spa_core.config.companion import (
    CompanionSettings as CompanionSettings,
)
from spa_core.config.companion import (
    known_fields,
)
from spa_core.config.mcp import (
    MAX_SECRET as MAX_SECRET,
)
from spa_core.config.mcp import (
    MAX_SECRET_KEYS as MAX_SECRET_KEYS,
)
from spa_core.config.mcp import (
    MAX_SKILLS_ON as MAX_SKILLS_ON,
)
from spa_core.config.mcp import (
    MCP_AUTH as MCP_AUTH,
)
from spa_core.config.mcp import (
    McpServerSettings as McpServerSettings,
)
from spa_core.config.mcp import (
    clean_names,
)
from spa_core.config.mcp import (
    mcp_url_problem as mcp_url_problem,
)
from spa_core.config.mcp import (
    secret_key_problem as secret_key_problem,
)
from spa_core.config.models import (
    CHATGPT_CONTEXT as CHATGPT_CONTEXT,
)
from spa_core.config.models import (
    CLOUD_CONTEXT as CLOUD_CONTEXT,
)
from spa_core.config.models import (
    CLOUD_MAX_TOKENS as CLOUD_MAX_TOKENS,
)
from spa_core.config.models import (
    CLOUD_PROVIDERS as CLOUD_PROVIDERS,
)
from spa_core.config.models import (
    COMPACT_MIN as COMPACT_MIN,
)
from spa_core.config.models import (
    CloudSettings as CloudSettings,
)
from spa_core.config.models import (
    ModelSettings as ModelSettings,
)
from spa_core.shared.urls import is_loopback_url as is_loopback_url
from spa_core.shared.urls import url_host as url_host

_SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_TRUST_MARKS = 1000


def _clean_marks(values: Any) -> dict[str, str]:
    """Trust marks by skill name. A value that is no digest becomes "": it trusts nothing but
    still says the skill was imported (ADR-0079)."""
    items = values.items() if isinstance(values, dict) else ()
    kept = {
        name: value if isinstance(value, str) and _DIGEST.fullmatch(value) else ""
        for name, value in items
        if isinstance(name, str) and _SKILL_NAME.fullmatch(name)
    }
    return dict(list(kept.items())[:MAX_TRUST_MARKS])


_APP_NAME = re.compile(r"[\w .+-]{1,64}")
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")

APPROVAL_MODES = ("manual", "auto")
TOOL_APPROVAL_CHOICES = ("ask", "never")  # ADR-0051 (omitted = default)
LEARNING_MODES = ("auto", "suggest", "off")  # ADR-0047
OLD_DEFAULT_STEPS, DEFAULT_STEPS, MAX_STEPS = 12, 50, 200
BROWSERS = ("auto", "edge", "chrome", "brave")  # ADR-0042
MAX_LOCAL_APPS = 50
MAX_USER_SITES = 200
EFFORT_MODES = ("off", "auto", "always")  # ADR-0056
PROACTIVITY_LEVELS = ("off", "notice", "suggest", "act")  # ADR-0060, ADR-0061
DEFAULT_IDLE_UNLOAD, MAX_IDLE_UNLOAD = 15, 24 * 60  # minutes; 0 = stay loaded (ADR-0058)
LOG_DAYS, DEFAULT_LOG_DAYS = (7, 30, 90, 0), 30  # activity log age; 0 = no limit (ADR-0073)
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def clock_time(value: Any, default: str) -> str:
    """A time of day as ``HH:MM`` (24 hours), or ``default``."""
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d:[0-5]\d", text):
            text = "0" + text
        if _CLOCK.fullmatch(text):
            return text
    return default


def app_key(name: str) -> str:
    """An app as SPA compares it: lower case, without folders or ``.exe``."""
    base = name.strip().lower().replace("/", "\\").rsplit("\\", 1)[-1]
    return base.removesuffix(".exe").strip()


def clean_app_names(names: Any) -> list[str]:
    """The user's list of local apps: unique names, at most 50."""
    out: list[str] = []
    for n in names if isinstance(names, list | tuple) else []:
        key = app_key(n) if isinstance(n, str) else ""
        if key and _APP_NAME.fullmatch(key) and key not in out:
            out.append(key)
    return out[:MAX_LOCAL_APPS]


def clean_sites(sites: Any) -> list[str]:
    """The user's sites: lower-case host names, unique, at most 200."""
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


@dataclass
class Settings:
    model: ModelSettings = field(default_factory=ModelSettings)
    cloud: CloudSettings = field(default_factory=CloudSettings)
    companion: CompanionSettings = field(default_factory=CompanionSettings)
    allowed_folders: list[str] = field(default_factory=list)
    disabled_tools: list[str] = field(default_factory=list)
    risk_overrides: dict[str, str] = field(default_factory=dict)
    always_allow: list[str] = field(default_factory=list)
    tool_approvals: dict[str, str] = field(default_factory=dict)
    mcp_servers: list[McpServerSettings] = field(default_factory=list)
    computer_use: bool = False
    computer_foreground: bool = True
    # ADR-0071: SPA's own pointer shows where it acts; the user's mouse is never moved.
    computer_pointer: bool = True
    local_apps: list[str] = field(default_factory=list)
    browser_use: bool = False
    browser: str = "auto"
    user_sites: list[str] = field(default_factory=list)
    enabled_skills: list[str] = field(default_factory=list)
    # ADR-0079: for imported skills, the digest of the files the user trusted ("" for none yet).
    # Only skills.trust and SPA's own editor change it.
    skills_trusted: dict[str, str] = field(default_factory=dict)
    approval_mode: str = "manual"
    learning_mode: str = "auto"
    max_steps: int = DEFAULT_STEPS
    memory_paused: bool = False
    user_name: str = ""
    # ADR-0054: ask the loaded model whether a task worked, and retry once where that is safe.
    outcome_check: bool = True
    # ADR-0054: tell the model which way a request probably goes. Off until measured better.
    routing: bool = False
    # ADR-0052: the companion checks for a new version at most once a day; the user can turn it off.
    update_check: bool = True
    # ADR-0056: whether SPA lets the model think harder on a hard step ("auto"), never, or always.
    effort_mode: str = "auto"
    # ADR-0058: minutes without use before the local model is unloaded to free memory; 0 = never.
    idle_unload_minutes: int = DEFAULT_IDLE_UNLOAD
    # ADR-0060, ADR-0061: what watches may do on their own. Off until the user chooses.
    proactivity_level: str = "off"
    # ADR-0060: no notices between these times (local clock, may pass midnight).
    quiet_hours_enabled: bool = True
    quiet_hours_start: str = "22:00"
    quiet_hours_end: str = "08:00"
    # ADR-0073: days an entry stays in the activity log; 0 = no age limit.
    log_days: int = DEFAULT_LOG_DAYS

    def __post_init__(self) -> None:
        self.max_steps = max(1, min(int(self.max_steps), MAX_STEPS))
        self.memory_paused = self.memory_paused is True
        self.computer_use = self.computer_use is True
        self.computer_foreground = self.computer_foreground is not False
        self.computer_pointer = self.computer_pointer is not False
        self.update_check = self.update_check is not False
        self.outcome_check = self.outcome_check is not False
        self.routing = self.routing is True
        if self.effort_mode not in EFFORT_MODES:
            self.effort_mode = "auto"
        try:
            minutes = int(self.idle_unload_minutes)
        except (TypeError, ValueError):
            minutes = DEFAULT_IDLE_UNLOAD
        self.idle_unload_minutes = max(0, min(minutes, MAX_IDLE_UNLOAD))
        if self.proactivity_level not in PROACTIVITY_LEVELS:
            self.proactivity_level = "off"
        self.quiet_hours_enabled = self.quiet_hours_enabled is not False
        self.quiet_hours_start = clock_time(self.quiet_hours_start, "22:00")
        self.quiet_hours_end = clock_time(self.quiet_hours_end, "08:00")
        if type(self.log_days) is not int or self.log_days not in LOG_DAYS:
            self.log_days = DEFAULT_LOG_DAYS
        self.local_apps = clean_app_names(self.local_apps)
        self.browser_use = self.browser_use is True
        if self.browser not in BROWSERS:
            self.browser = "auto"
        self.user_sites = clean_sites(self.user_sites)
        self.enabled_skills = clean_names(self.enabled_skills, _SKILL_NAME, limit=MAX_SKILLS_ON)
        self.skills_trusted = _clean_marks(self.skills_trusted)
        if self.approval_mode not in APPROVAL_MODES:
            self.approval_mode = "manual"
        if self.learning_mode not in LEARNING_MODES:
            self.learning_mode = "auto"
        raw_approvals = self.tool_approvals if isinstance(self.tool_approvals, dict) else {}
        self.tool_approvals = {
            str(k): str(v)
            for k, v in raw_approvals.items()
            if isinstance(k, str) and k.strip() and v in TOOL_APPROVAL_CHOICES
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def for_agent(self) -> Settings:
        """Settings view for the agent: swaps in cloud model context/alias when enabled."""
        c = self.cloud
        if not c.provider:
            return self
        name = c.model_name()
        view = replace(
            self.model,
            alias=name,
            context=c.context(),
            max_tokens=CLOUD_MAX_TOKENS,
            compact_at=0,
            external_url=f"cloud:{c.provider}",
            vision={name: True} if c.images.get(c.provider) else {},
            projectors={},
        )
        return replace(self, model=view)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        model = ModelSettings(**known_fields(ModelSettings, data.get("model", {})))
        cloud = CloudSettings(**known_fields(CloudSettings, data.get("cloud", {})))
        companion = CompanionSettings.from_dict(data.get("companion", {}))
        servers = [
            McpServerSettings(**known_fields(McpServerSettings, s))
            for s in data.get("mcp_servers", [])
        ]
        rest = known_fields(cls, data)
        if rest.get("max_steps") == OLD_DEFAULT_STEPS:
            rest["max_steps"] = DEFAULT_STEPS
        for key in ("model", "mcp_servers", "companion", "cloud"):
            rest.pop(key, None)
        return cls(model=model, cloud=cloud, companion=companion, mcp_servers=servers, **rest)
