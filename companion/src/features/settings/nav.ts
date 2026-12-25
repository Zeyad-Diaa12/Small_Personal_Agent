// Settings navigation tree, icons, keywords, and deep-link route resolution.
// Kept free of Svelte runtime imports so both the app and Node unit tests can import it directly.

export type SectionId =
  | "start"
  | "companion"
  | "model"
  | "desktop"
  | "integrations"
  | "watches"
  | "safety"
  | "profile"
  | "about";

/** Legacy & deep-link tab ids accepted by `resolveRoute`, StartPage, What's New, and update banners. */
export type Tab =
  | SectionId
  | "character"
  | "behavior"
  | "appearance"
  | "shortcuts"
  | "models"
  | "effort"
  | "permissions"
  | "folders"
  | "tools"
  | "egress"
  | "automations"
  | "capabilities"
  | "computer"
  | "browser"
  | "mcp"
  | "skills"
  | "data"
  | "you"
  | "defaults"
  | "memory"
  | "activity";

export interface SubTabDef {
  id: string;
  label: string;
  icon: string;
  subtitle: string;
  keywords: string[];
}

export interface SectionDef {
  id: SectionId;
  label: string;
  icon: string;
  title: string;
  subtitle: string;
  keywords: string[];
  subTabs?: SubTabDef[];
}

export const SECTIONS: SectionDef[] = [
  {
    id: "start",
    label: "Start",
    icon: "sparkle",
    title: "Getting started",
    subtitle: "What makes SPA yours, and what is left to set up.",
    keywords: ["welcome", "setup", "checklist", "tour", "whats new"],
  },
  {
    id: "companion",
    label: "Companion",
    icon: "face",
    title: "Companion",
    subtitle: "How SPA looks, behaves on your desktop, and responds to your keys.",
    keywords: [
      "character",
      "companion",
      "sleep",
      "summon",
      "hud",
      "opacity",
      "chatter",
      "appearance",
      "outfit",
      "hair",
      "scale",
      "shortcut",
      "hotkeys",
      "keyboard",
    ],
    subTabs: [
      {
        id: "behavior",
        label: "Behavior",
        icon: "gear",
        subtitle: "Summon, sleep, size, HUD, opacity and chatter.",
        keywords: [
          "companion",
          "character",
          "sleep",
          "corner",
          "summon",
          "selection",
          "excluded",
          "approval",
          "hud",
          "opacity",
          "chatter",
          "size",
        ],
      },
      {
        id: "appearance",
        label: "Appearance",
        icon: "shirt",
        subtitle: "Make the character yours: hair, outfit, colours, accessories, and bed.",
        keywords: [
          "appearance",
          "look",
          "style",
          "hair",
          "outfit",
          "clothes",
          "accessories",
          "bed",
          "colors",
          "reactions",
        ],
      },
      {
        id: "shortcuts",
        label: "Shortcuts",
        icon: "keyboard",
        subtitle: "Choose the keys for SPA's actions and emergency stop.",
        keywords: [
          "shortcut",
          "shortcuts",
          "hotkey",
          "hotkeys",
          "keys",
          "keyboard",
          "summon keys",
          "kill switch",
          "stop everything",
          "emergency stop",
          "gestures",
          "mouse",
        ],
      },
    ],
  },
  {
    id: "model",
    label: "Models & Thinking",
    icon: "cpu",
    title: "Models & Thinking",
    subtitle: "Where SPA thinks, how hard, and when it frees memory.",
    keywords: [
      "model",
      "llm",
      "slm",
      "gpu",
      "vulkan",
      "cloud",
      "openrouter",
      "chatgpt",
      "vision",
      "effort",
      "thinking",
      "standby",
      "unload",
      "ram",
      "vram",
      "speed",
    ],
    subTabs: [
      {
        id: "models",
        label: "Local & cloud",
        icon: "cpu",
        subtitle: "Choose where SPA thinks, on this computer or a cloud service you pick, plus vision and speed.",
        keywords: [
          "local",
          "cloud",
          "openrouter",
          "chatgpt",
          "gguf",
          "llama",
          "gpu",
          "vulkan",
          "vision",
          "screenshots",
          "context",
          "compact",
          "summarize",
          "speed",
        ],
      },
      {
        id: "effort",
        label: "Thinking & standby",
        icon: "bolt",
        subtitle: "Choose how much SPA thinks on each step, and when it unloads the local model to save RAM.",
        keywords: [
          "effort",
          "adaptive",
          "deep thinking",
          "reasoning",
          "standby",
          "idle",
          "unload",
          "memory",
          "ram",
          "vram",
        ],
      },
    ],
  },
  {
    id: "desktop",
    label: "Desktop & Apps",
    icon: "monitor",
    title: "Desktop & Apps",
    subtitle: "How SPA operates your apps, websites, and preferred defaults.",
    keywords: [
      "capabilities",
      "desktop",
      "computer use",
      "cua",
      "browser",
      "edge",
      "chrome",
      "brave",
      "default apps",
      "apps",
    ],
    subTabs: [
      {
        id: "computer",
        label: "Computer use",
        icon: "monitor",
        subtitle: "Let SPA read and use the windows of your apps through cua-driver.",
        keywords: [
          "computer",
          "cua",
          "windows",
          "apps",
          "accessibility",
          "click",
          "type",
          "mouse",
          "pointer",
        ],
      },
      {
        id: "browser",
        label: "Browser",
        icon: "globe",
        subtitle: "Let SPA use websites in its own browser profile, with normal sign-in windows.",
        keywords: [
          "browser",
          "web",
          "edge",
          "chrome",
          "brave",
          "playwright",
          "sign in",
          "sites",
          "agent profile",
          "profile",
          "autofill",
          "fill",
          "forms",
          "contact",
          "address",
          "email",
          "phone",
          "birthday",
          "own answers",
        ],
      },
      {
        id: "defaults",
        label: "Default apps",
        icon: "apps",
        subtitle: "The app or website SPA uses for each kind of task so it does not ask which one.",
        keywords: ["defaults", "default apps", "apps", "email", "music", "notes", "calendar"],
      },
    ],
  },
  {
    id: "integrations",
    label: "Integrations",
    icon: "plug",
    title: "Integrations",
    subtitle: "Connected MCP services and reusable skills.",
    keywords: ["integrations", "mcp", "marketplace", "servers", "oauth", "plugins", "skills", "drafts"],
    subTabs: [
      {
        id: "mcp",
        label: "MCP servers",
        icon: "plug",
        subtitle: "Extra tools from local or remote MCP servers. Each new tool starts at unknown risk.",
        keywords: [
          "mcp",
          "marketplace",
          "catalog",
          "connect",
          "servers",
          "oauth",
          "own app",
          "client id",
          "client secret",
          "service account",
          "sign-in server",
          "callback",
          "permissions",
          "scopes",
          "remote",
          "integrations",
          "plugins",
        ],
      },
      {
        id: "skills",
        label: "Skills",
        icon: "star",
        subtitle: "Reusable instructions SPA follows when a task fits, plus quarantined skill drafts.",
        keywords: [
          "skills",
          "drafts",
          "slash",
          "quarantine",
          "rollback",
          "history",
          "workflows",
          "trust",
          "check",
          "imported",
          "untrusted",
          "triggers",
          "compatibility",
          "allowed tools",
          "search",
        ],
      },
    ],
  },
  {
    id: "watches",
    label: "Automations",
    icon: "bell",
    title: "Automations",
    subtitle: "Watches, approved local routines, MCP read grants, and proven reflexes.",
    keywords: [
      "automations",
      "watches",
      "routines",
      "act",
      "ask later",
      "grants",
      "proactive",
      "inbox",
      "quiet hours",
      "schedule",
      "folder watch",
      "page watch",
      "reflex",
      "notifications",
    ],
  },
  {
    id: "safety",
    label: "Safety & Privacy",
    icon: "shield",
    title: "Safety & Privacy",
    subtitle: "Approvals, allowed folders, per-tool rules, network egress, and activity log.",
    keywords: [
      "safety",
      "privacy",
      "permissions",
      "approval",
      "manual",
      "auto",
      "folders",
      "tools",
      "risk",
      "egress",
      "network",
      "leaves",
      "activity",
      "audit",
      "log",
    ],
    subTabs: [
      {
        id: "folders",
        label: "Approvals & folders",
        icon: "folder",
        subtitle: "Pick Manual or Auto approval mode and folders where SPA may work without asking.",
        keywords: ["approval", "manual", "auto", "allowed", "folders", "files", "recycle"],
      },
      {
        id: "tools",
        label: "Tool permissions",
        icon: "tools",
        subtitle: "Turn any tool on or off, or set Default, Ask first, or Never ask.",
        keywords: ["tools", "rules", "override", "never ask", "ask first", "always asks", "risk", "cua"],
      },
      {
        id: "egress",
        label: "What leaves this PC",
        icon: "globe",
        subtitle: "Live audit of every feature that can send data off this computer.",
        keywords: [
          "egress",
          "privacy",
          "network",
          "offline",
          "cloud",
          "telemetry",
          "updates",
          "mcp",
          "browser",
          "watches",
        ],
      },
      {
        id: "activity",
        label: "Activity log",
        icon: "list",
        subtitle: "Every action, check and approval, newest first.",
        keywords: [
          "activity",
          "audit",
          "log",
          "trace",
          "history",
          "keep activity",
          "retention",
          "days",
          "no limit",
          "clear activity",
          "clear log",
        ],
      },
    ],
  },
  {
    id: "profile",
    label: "Profile & Memory",
    icon: "brain",
    title: "Profile & Memory",
    subtitle: "What SPA knows about you, learns from tasks, and keeps in past chats.",
    keywords: [
      "profile",
      "data",
      "about you",
      "memory",
      "facts",
      "learn",
      "lessons",
      "chats",
      "history",
    ],
    subTabs: [
      {
        id: "you",
        label: "About you",
        icon: "person",
        subtitle: "What SPA knows about you and how you like replies. Stored only on this computer.",
        keywords: ["about you", "profile", "name", "preferences", "reply style"],
      },
      {
        id: "memory",
        label: "Memory & learning",
        icon: "brain",
        subtitle: "Facts SPA keeps about you, Learn from tasks, learned lessons, and past chats.",
        keywords: [
          "memory",
          "facts",
          "chats",
          "sqlite",
          "forget",
          "learn",
          "lessons",
          "fixes",
          "delete",
        ],
      },
    ],
  },
  {
    id: "about",
    label: "About",
    icon: "info",
    title: "About",
    subtitle: "Version, updates and license.",
    keywords: ["about", "version", "updates", "license", "apache", "whats new"],
  },
];

export const SECTION_MAP: Record<SectionId, SectionDef> = Object.fromEntries(
  SECTIONS.map((s) => [s.id, s]),
) as Record<SectionId, SectionDef>;

export interface SettingsRoute {
  section: SectionId;
  sub?: string;
  /** A row to focus on the page, from a `page#row` deep link (Shortcuts uses action ids). */
  anchor?: string;
}

export const ROUTE_ALIASES: Record<string, SettingsRoute> = {
  start: { section: "start" },
  companion: { section: "companion", sub: "behavior" },
  character: { section: "companion", sub: "behavior" },
  behavior: { section: "companion", sub: "behavior" },
  appearance: { section: "companion", sub: "appearance" },
  shortcuts: { section: "companion", sub: "shortcuts" },
  hotkeys: { section: "companion", sub: "shortcuts" },
  keys: { section: "companion", sub: "shortcuts" },
  keyboard: { section: "companion", sub: "shortcuts" },
  "kill-switch": { section: "companion", sub: "shortcuts" },
  model: { section: "model", sub: "models" },
  models: { section: "model", sub: "models" },
  effort: { section: "model", sub: "effort" },
  standby: { section: "model", sub: "effort" },
  desktop: { section: "desktop", sub: "computer" },
  capabilities: { section: "desktop", sub: "computer" },
  computer: { section: "desktop", sub: "computer" },
  browser: { section: "desktop", sub: "browser" },
  defaults: { section: "desktop", sub: "defaults" },
  integrations: { section: "integrations", sub: "mcp" },
  mcp: { section: "integrations", sub: "mcp" },
  skills: { section: "integrations", sub: "skills" },
  watches: { section: "watches" },
  automations: { section: "watches" },
  safety: { section: "safety", sub: "folders" },
  permissions: { section: "safety", sub: "folders" },
  folders: { section: "safety", sub: "folders" },
  tools: { section: "safety", sub: "tools" },
  egress: { section: "safety", sub: "egress" },
  activity: { section: "safety", sub: "activity" },
  profile: { section: "profile", sub: "you" },
  data: { section: "profile", sub: "you" },
  you: { section: "profile", sub: "you" },
  memory: { section: "profile", sub: "memory" },
  about: { section: "about" },
};

/** Resolve any section id or legacy/deep-link tab id to a `{ section, sub }` pair. A `#row`
 * suffix (`shortcuts#summon`) names a row to focus. */
export function resolveRoute(target: string | null | undefined): SettingsRoute | null {
  if (!target) return null;
  const [page, anchor] = target.trim().split("#", 2);
  const route = ROUTE_ALIASES[page.toLowerCase()];
  if (!route) return null;
  return anchor ? { ...route, anchor } : route;
}

export interface SearchHit {
  key: string;
  section: SectionId;
  sub?: string;
  sectionLabel: string;
  label: string;
  icon: string;
  haystack: string;
  /** A row on the page to scroll to and outline. */
  anchor?: string;
}

export function buildBaseSearchIndex(): SearchHit[] {
  return SECTIONS.flatMap<SearchHit>((sec) => {
    if (!sec.subTabs?.length) {
      return [
        {
          key: sec.id,
          section: sec.id,
          sectionLabel: sec.label,
          label: sec.label,
          icon: sec.icon,
          haystack: `${sec.label} ${sec.title} ${sec.subtitle} ${sec.keywords.join(" ")}`.toLowerCase(),
        },
      ];
    }
    return sec.subTabs.map((st) => ({
      key: `${sec.id}:${st.id}`,
      section: sec.id,
      sub: st.id,
      sectionLabel: sec.label,
      label: st.label,
      icon: st.icon,
      haystack: `${sec.label} ${st.label} ${st.subtitle} ${sec.keywords.join(" ")} ${st.keywords.join(" ")}`.toLowerCase(),
    }));
  });
}
