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
_APP_NAME = re.compile(r"[\w .+-]{1,64}")
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")

APPROVAL_MODES = ("manual", "auto")
TOOL_APPROVAL_CHOICES = ("ask", "never")  # ADR-0051 (omitted = default)
LEARNING_MODES = ("auto", "suggest", "off")  # ADR-0047
OLD_DEFAULT_STEPS, DEFAULT_STEPS, MAX_STEPS = 12, 60, 200
BROWSERS = ("auto", "edge", "chrome", "brave")  # ADR-0042
MAX_LOCAL_APPS = 50
MAX_USER_SITES = 200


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
    local_apps: list[str] = field(default_factory=list)
    browser_use: bool = False
    browser: str = "auto"
    user_sites: list[str] = field(default_factory=list)
    enabled_skills: list[str] = field(default_factory=list)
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

    def __post_init__(self) -> None:
        self.max_steps = max(1, min(int(self.max_steps), MAX_STEPS))
        self.memory_paused = self.memory_paused is True
        self.computer_use = self.computer_use is True
        self.computer_foreground = self.computer_foreground is not False
        self.update_check = self.update_check is not False
        self.outcome_check = self.outcome_check is not False
        self.routing = self.routing is True
        self.local_apps = clean_app_names(self.local_apps)
        self.browser_use = self.browser_use is True
        if self.browser not in BROWSERS:
            self.browser = "auto"
        self.user_sites = clean_sites(self.user_sites)
        self.enabled_skills = clean_names(self.enabled_skills, _SKILL_NAME, limit=MAX_SKILLS_ON)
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
        companion = CompanionSettings(**known_fields(CompanionSettings, data.get("companion", {})))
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
