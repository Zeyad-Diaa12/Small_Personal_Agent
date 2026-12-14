// Shared navigation, labels, search index, and formatting for the 9 Settings sections.

import { ACTIONS } from "../../platform/shortcuts.svelte";

export type SectionId =
  | "start"
  | "character"
  | "shortcuts"
  | "model"
  | "permissions"
  | "watches"
  | "capabilities"
  | "data"
  | "about";

/** Legacy & deep-link tab ids accepted by `resolveRoute`, StartPage, What's New, and update banners. */
export type Tab =
  | SectionId
  | "companion"
  | "appearance"
  | "effort"
  | "folders"
  | "tools"
  | "egress"
  | "computer"
  | "browser"
  | "mcp"
  | "skills"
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
    id: "character",
    label: "Character",
    icon: "face",
    title: "Character",
    subtitle: "How the character behaves on your desktop.",
    keywords: ["companion", "sleep", "summon", "hud", "opacity", "chatter", "appearance", "outfit", "hair", "scale"],
    subTabs: [
      {
        id: "behavior",
        label: "Behavior",
        icon: "face",
        subtitle: "Summon, sleep, size and chatter.",
        keywords: ["companion", "sleep", "corner", "summon", "selection", "excluded", "approval", "hud", "opacity", "chatter", "size"],
      },
      {
        id: "appearance",
        label: "Appearance",
        icon: "shirt",
        subtitle: "Make the character yours: hair, outfit, colours, accessories, and bed.",
        keywords: ["appearance", "look", "style", "hair", "outfit", "clothes", "accessories", "bed", "colors", "reactions"],
      },
    ],
  },
  {
    id: "shortcuts",
    label: "Shortcuts",
    icon: "keyboard",
    title: "Shortcuts",
    subtitle: "Choose the keys for SPA's actions.",
    keywords: ["shortcut", "shortcuts", "hotkey", "hotkeys", "keys", "keyboard", "summon keys", "kill switch", "stop everything", "emergency stop", "gestures", "mouse"],
  },
  {
    id: "model",
    label: "Models",
    icon: "cpu",
    title: "Models",
    subtitle: "Where SPA thinks, how hard, and when it frees memory.",
    keywords: ["model", "llm", "slm", "gpu", "vulkan", "cloud", "openrouter", "chatgpt", "vision", "effort", "thinking", "standby", "unload", "ram", "vram", "speed"],
    subTabs: [
      {
        id: "models",
        label: "Local & cloud",
        icon: "cpu",
        subtitle: "Choose where SPA thinks, on this computer or a cloud service you pick, plus vision and speed.",
        keywords: ["local", "cloud", "openrouter", "chatgpt", "gguf", "llama", "gpu", "vulkan", "vision", "screenshots", "context", "compact", "summarize", "speed"],
      },
      {
        id: "effort",
        label: "Thinking & standby",
        icon: "bolt",
        subtitle: "Control when SPA thinks harder on tricky steps and when it unloads the local model to save RAM.",
        keywords: ["effort", "adaptive", "deep thinking", "reasoning", "standby", "idle", "unload", "memory", "ram", "vram"],
      },
    ],
  },
  {
    id: "permissions",
    label: "Permissions",
    icon: "shield",
    title: "Permissions",
    subtitle: "What SPA may do without asking you.",
    keywords: ["permissions", "approval", "manual", "auto", "folders", "tools", "risk", "egress", "privacy", "network", "leaves"],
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
        label: "Tools",
        icon: "tools",
        subtitle: "Turn any tool on or off, or set Default, Ask first, or Never ask.",
        keywords: ["tools", "rules", "override", "never ask", "ask first", "risk", "cua"],
      },
      {
        id: "egress",
        label: "What leaves this PC",
        icon: "globe",
        subtitle: "Live audit of every feature that can send data off this computer.",
        keywords: ["egress", "privacy", "network", "offline", "cloud", "telemetry", "updates", "mcp", "browser", "watches"],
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
    id: "capabilities",
    label: "Capabilities",
    icon: "plug",
    title: "Capabilities",
    subtitle: "Computer use, built-in browser, MCP servers, and reusable skills.",
    keywords: ["capabilities", "computer use", "cua", "browser", "edge", "chrome", "brave", "mcp", "skills", "drafts"],
    subTabs: [
      {
        id: "computer",
        label: "Computer use",
        icon: "monitor",
        subtitle: "Let SPA read and use the windows of your apps through cua-driver.",
        keywords: ["computer", "cua", "windows", "apps", "accessibility", "click", "type", "mouse", "pointer"],
      },
      {
        id: "browser",
        label: "Browser",
        icon: "globe",
        subtitle: "Let SPA use websites in its own browser profile, with normal sign-in windows.",
        keywords: ["browser", "web", "edge", "chrome", "brave", "playwright", "sign in", "sites"],
      },
      {
        id: "mcp",
        label: "MCP servers",
        icon: "plug",
        subtitle: "Extra tools from local or remote MCP servers. Each new tool starts at unknown risk.",
        keywords: ["mcp", "marketplace", "catalog", "connect", "servers", "oauth", "remote", "integrations", "plugins"],
      },
      {
        id: "skills",
        label: "Skills",
        icon: "bolt",
        subtitle: "Reusable instructions SPA follows when a task fits, plus quarantined skill drafts.",
        keywords: ["skills", "drafts", "slash", "quarantine", "rollback", "history"],
      },
    ],
  },
  {
    id: "data",
    label: "Your data",
    icon: "brain",
    title: "Your data",
    subtitle: "Your profile, default apps, local memory, past chats, and full activity log.",
    keywords: ["data", "about you", "profile", "default apps", "memory", "chats", "history", "activity", "audit", "log"],
    subTabs: [
      {
        id: "you",
        label: "About you",
        icon: "person",
        subtitle: "What SPA knows about you and how you like replies. Stored only on this computer.",
        keywords: ["about you", "profile", "name", "preferences"],
      },
      {
        id: "defaults",
        label: "Default apps",
        icon: "apps",
        subtitle: "The app or website SPA uses for each kind of task so it does not ask which one.",
        keywords: ["defaults", "apps", "email", "music", "notes", "calendar"],
      },
      {
        id: "memory",
        label: "Memory & chats",
        icon: "brain",
        subtitle: "Facts SPA keeps about you, learned lessons, and your past chats.",
        keywords: ["memory", "facts", "chats", "sqlite", "forget", "lessons", "delete"],
      },
      {
        id: "activity",
        label: "Activity",
        icon: "list",
        subtitle: "Every action, check and approval, newest first.",
        keywords: ["activity", "audit", "log", "trace", "history"],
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

const ROUTE_ALIASES: Record<string, SettingsRoute> = {
  start: { section: "start" },
  character: { section: "character", sub: "behavior" },
  companion: { section: "character", sub: "behavior" },
  behavior: { section: "character", sub: "behavior" },
  appearance: { section: "character", sub: "appearance" },
  shortcuts: { section: "shortcuts" },
  hotkeys: { section: "shortcuts" },
  keys: { section: "shortcuts" },
  keyboard: { section: "shortcuts" },
  "kill-switch": { section: "shortcuts" },
  model: { section: "model", sub: "models" },
  models: { section: "model", sub: "models" },
  effort: { section: "model", sub: "effort" },
  standby: { section: "model", sub: "effort" },
  permissions: { section: "permissions", sub: "folders" },
  folders: { section: "permissions", sub: "folders" },
  tools: { section: "permissions", sub: "tools" },
  egress: { section: "permissions", sub: "egress" },
  watches: { section: "watches" },
  capabilities: { section: "capabilities", sub: "computer" },
  computer: { section: "capabilities", sub: "computer" },
  browser: { section: "capabilities", sub: "browser" },
  mcp: { section: "capabilities", sub: "mcp" },
  skills: { section: "capabilities", sub: "skills" },
  data: { section: "data", sub: "you" },
  you: { section: "data", sub: "you" },
  defaults: { section: "data", sub: "defaults" },
  memory: { section: "data", sub: "memory" },
  activity: { section: "data", sub: "activity" },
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

export const SEARCH_INDEX: SearchHit[] = SECTIONS.flatMap<SearchHit>((sec) => {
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

// Each shortcut action is its own hit, so "stop" or "summon keys" lands on the row.
const SHORTCUTS_SECTION = SECTIONS.find((s) => s.id === "shortcuts")!;
SEARCH_INDEX.push(
  ...[...ACTIONS, { id: "send_with", label: "Send a message", help: "Enter sends or Ctrl+Enter sends." }].map<SearchHit>((a) => ({
    key: `shortcuts#${a.id}`,
    section: "shortcuts",
    sectionLabel: SHORTCUTS_SECTION.label,
    label: a.label,
    icon: SHORTCUTS_SECTION.icon,
    anchor: a.id,
    haystack: `${a.label} ${a.help} shortcut keys`.toLowerCase(),
  })),
);

/** A timestamp as "Dec 1, 14:03:22" in the user's locale. */
export const when = (t: string) => {
  const d = new Date(t);
  return isNaN(+d) ? t : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
};

/** What each approval mode asks for (ADR-0027, ADR-0041), worded the same everywhere. */
export const MODE_TEXT = {
  manual: "Asks before anything risky, by risk level.",
  auto: "Works without asking. Still asks before payments, deleting and running programs, and before sending your own data off this computer after reading something written by others.",
} as const;
