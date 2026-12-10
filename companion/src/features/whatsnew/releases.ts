// Versioned "What's New" feed shown once after an upgrade and reopenable from Settings.
// Add every future release at the top of RELEASES so users automatically see new updates.

import type { Tab } from "../settings/format";

export interface ReleaseFeature {
  icon: string;
  title: string;
  summary: string;
  tab?: Tab;
  action?: string;
}

export interface ReleaseNote {
  version: string;
  date: string;
  headline: string;
  items: ReleaseFeature[];
}

export const RELEASES: ReleaseNote[] = [
  {
    version: "0.3.1",
    date: "2026-12-10",
    headline: "Graphics card support built in, and fewer mistakes",
    items: [
      {
        icon: "cpu",
        title: "Your graphics card, ready to use",
        summary: "SPA now comes with what it needs to run its AI on a graphics card, with nothing extra to download. If your model is running on the processor, press Use the GPU.",
        tab: "model",
        action: "Open Model",
      },
      {
        icon: "person",
        title: "No sending to made-up addresses",
        summary: "Before SPA sends to an email address or phone number that neither you nor anything it read ever gave, it has to look it up or ask you.",
      },
      {
        icon: "list",
        title: "Finished tasks get a second look",
        summary: "SPA says when it isn't sure a task worked, and tries once more when that is safe. Turn this off under Model → Advanced.",
        tab: "model",
        action: "Open Model",
      },
      {
        icon: "folder",
        title: "Fewer unnecessary questions",
        summary: "SPA looks around before asking you, and creates new files in your allowed folders right away, with Undo.",
      },
    ],
  },
  {
    version: "0.3.0",
    date: "2026-12-07",
    headline: "Updates arrive inside SPA, and a tidier Settings",
    items: [
      {
        icon: "download",
        title: "New versions, right in SPA",
        summary: "SPA checks once a day whether a newer version exists and tells you in the chat. You choose when to install; your settings, chats and models stay. Turn the check off in About.",
        tab: "about",
        action: "Open About",
      },
      {
        icon: "tools",
        title: "Clearer Settings pages",
        summary: "Consistent status labels on every page, a readable speed test date, a clear Paused state in the chat, and no duplicate allowed folders.",
      },
    ],
  },
  {
    version: "0.2.1",
    date: "2026-12-07",
    headline: "Full per-tool control, smoother browser sign-ins, self-improvement & UI polish",
    items: [
      {
        icon: "tools",
        title: "Full approval control for every tool (including CUA)",
        summary: "Set Default, Ask first, or Never ask on any tool — including Computer use and destructive tools — with a clear risk warning and plain-language risk guide.",
        tab: "tools",
        action: "Open Tools",
      },
      {
        icon: "globe",
        title: "Normal sign-in window & signed-in sites",
        summary: "Sign in to strict sites like Google in a normal browser window right from a waiting task, and view or sign out of saved sites in Settings → Browser.",
        tab: "browser",
        action: "Open Browser",
      },
      {
        icon: "bolt",
        title: "Self-improvement loop: learned fixes & skill drafts",
        summary: "SPA remembers fixes when a tool recovers, suggests memory updates with Undo, and drafts reusable skills in quarantine for your approval.",
        tab: "skills",
        action: "Open Skills",
      },
      {
        icon: "clip",
        title: "Drop images & files straight onto SPA",
        summary: "Drag files or screenshots onto the character or chat box — images are resized on your PC and never stored, and files are sent safely by path.",
      },
      {
        icon: "shirt",
        title: "Richer pixel companion & Appearance studio",
        summary: "New accessories, fresh click and drag reactions, reaction preview buttons in the Appearance studio, and a crisp pixel-art UI refresh across Settings and Chat.",
        tab: "appearance",
        action: "Customize look",
      },
      {
        icon: "apps",
        title: "Default apps & Task Undo reports",
        summary: "Tell SPA which app or website to use for email, music, or notes, and undo a whole task's file changes in one click from its report card.",
        tab: "defaults",
        action: "Default apps",
      },
    ],
  },
  {
    version: "0.2.0",
    date: "2026-12-05",
    headline: "Browser use, Auto mode, cloud option, and companion studio",
    items: [
      {
        icon: "globe",
        title: "Built-in Browser use",
        summary: "Let SPA read and navigate websites in its own Edge, Chrome, or Brave profile without touching your everyday browsing.",
        tab: "browser",
      },
      {
        icon: "cpu",
        title: "Optional cloud models & GPU runtime",
        summary: "Run local models faster with Vulkan GPU acceleration, or optionally connect OpenRouter or your ChatGPT plan.",
        tab: "model",
      },
      {
        icon: "brain",
        title: "About you profile & local memory",
        summary: "Keep personal preferences on your PC with full Undo controls and searchable chat history.",
        tab: "memory",
      },
    ],
  },
];

export const LATEST_RELEASE: ReleaseNote = RELEASES[0];

const SEEN_KEY = "spa.whatsnew.seen";
const FORCE_OPEN_KEY = "spa.whatsnew.open";

function readStorage(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

function removeStorage(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

export function currentReleaseVersion(coreVersion?: string | null): string {
  const clean = (coreVersion ?? "").trim();
  return clean || LATEST_RELEASE.version;
}

export function seenWhatsNewVersion(): string | null {
  return readStorage(SEEN_KEY);
}

export function hasUnseenWhatsNew(coreVersion?: string | null): boolean {
  const seen = seenWhatsNewVersion();
  const target = currentReleaseVersion(coreVersion);
  return seen !== target;
}

export function markWhatsNewSeen(coreVersion?: string | null): void {
  writeStorage(SEEN_KEY, currentReleaseVersion(coreVersion));
}

export function requestOpenWhatsNew(): void {
  writeStorage(FORCE_OPEN_KEY, "1");
}

export function consumeOpenWhatsNewRequest(): boolean {
  if (readStorage(FORCE_OPEN_KEY) !== "1") return false;
  removeStorage(FORCE_OPEN_KEY);
  return true;
}
