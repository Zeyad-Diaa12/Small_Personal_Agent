// Shared labels and formatting for the settings pages.

export type Tab = "start" | "companion" | "appearance" | "model" | "folders" | "tools" | "computer" | "browser" | "mcp" | "skills" | "you" | "defaults" | "memory" | "activity" | "about";

export const NAV: { group: string; items: [Tab, string, string][] }[] = [
  { group: "", items: [["start", "Getting started", "sparkle"], ["companion", "Companion", "face"], ["appearance", "Appearance", "shirt"], ["model", "Model", "cpu"]] },
  { group: "Permissions", items: [["folders", "Allowed folders", "folder"], ["tools", "Tools", "tools"]] },
  { group: "Connections", items: [["computer", "Computer use", "monitor"], ["browser", "Browser", "globe"], ["mcp", "MCP servers", "plug"], ["skills", "Skills", "bolt"]] },
  { group: "Your data", items: [["you", "About you", "person"], ["defaults", "Default apps", "apps"], ["memory", "Memory & chats", "brain"], ["activity", "Activity log", "list"]] },
  { group: "", items: [["about", "About", "info"]] },
];

export const TITLES: Record<Tab, [string, string]> = {
  start: ["Getting started", "What makes SPA yours, and what is left to set up."],
  companion: ["Companion", "How the character behaves on your desktop."],
  appearance: ["Appearance", "Make the character yours: hair, outfit, colours and accessories."],
  model: ["Model", "Choose where SPA thinks, on this computer or a cloud service you pick, and when it can see the screen."],
  folders: ["Allowed folders", "SPA may create, move and write files here without asking. Anywhere else it asks first."],
  tools: ["Tools", "What SPA can use, and when it has to ask you first."],
  computer: ["Computer use", "Let SPA read and use the windows of your apps, through cua-driver, which comes with SPA."],
  browser: ["Browser", "Let SPA use websites in its own browser window."],
  mcp: ["MCP servers", "Extra tools from MCP servers on this computer or remote. Each tool starts at unknown risk, so SPA asks before using it."],
  skills: ["Skills", "Instructions SPA follows when a task fits: yours, or imported from a folder. Turn each one on or off."],
  defaults: ["Default apps", "The app or website SPA uses for each kind of task, so it does not ask which one."],
  you: ["About you", "What SPA knows about you and how you like replies. Stored only on this computer."],
  memory: ["Memory & chats", "Facts SPA keeps about you, and your past chats. Stored only on this computer."],
  activity: ["Activity log", "Every action, check and approval, newest first."],
  about: ["About", "SPA, your small personal agent."],
};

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
