// Shared navigation, search index (with shortcut actions), and formatting for Settings.

import { ACTIONS } from "../../platform/shortcuts.svelte";
import {
  ROUTE_ALIASES,
  SECTION_MAP,
  SECTIONS,
  buildBaseSearchIndex,
  resolveRoute,
  type SearchHit,
  type SectionDef,
  type SectionId,
  type SettingsRoute,
  type SubTabDef,
  type Tab,
} from "./nav";

export {
  ROUTE_ALIASES,
  SECTION_MAP,
  SECTIONS,
  resolveRoute,
  type SearchHit,
  type SectionDef,
  type SectionId,
  type SettingsRoute,
  type SubTabDef,
  type Tab,
};

export const SEARCH_INDEX: SearchHit[] = [
  ...buildBaseSearchIndex(),
  // Each shortcut action is its own hit, so "stop" or "summon keys" lands on the exact row.
  ...[...ACTIONS, { id: "send_with", label: "Send a message", help: "Enter sends or Ctrl+Enter sends." }].map<SearchHit>((a) => ({
    key: `companion:shortcuts#${a.id}`,
    section: "companion",
    sub: "shortcuts",
    sectionLabel: "Companion › Shortcuts",
    label: a.label,
    icon: "keyboard",
    anchor: a.id,
    haystack: `${a.label} ${a.help} shortcut keys`.toLowerCase(),
  })),
];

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
