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
    version: "0.4.4",
    date: "2026-12-25",
    headline: "SPA sees your whole desktop",
    items: [
      {
        icon: "monitor",
        title: "Every display, not only the main one",
        summary: "Ask what is on your screens and SPA looks at up to three displays, or at the one you name. It also knows which windows are behind others or minimized. If you use a cloud model, what it looks at goes to that provider.",
      },
      {
        icon: "globe",
        title: "It knows your open tabs",
        summary: "SPA sees the names of the tabs open in Chrome, Edge or Brave and can switch to one instead of opening the site again. A cloud model gets these names too. SPA stays out of private windows, now in Chrome and Brave as well.",
      },
      {
        icon: "list",
        title: "See what SPA saw",
        summary: "When SPA looks at a picture of your screen, the step in the chat shows it. Click it to see it large. The pictures stay in memory only and are gone when SPA closes.",
      },
      {
        icon: "check",
        title: "Fewer tasks that stop too early",
        summary: "With Qwen3.5 4B, SPA checks once whether an answer only offers or describes what you asked for, and then does it. It still asks before anything sensitive.",
      },
    ],
  },
  {
    version: "0.4.3",
    date: "2026-12-25",
    headline: "SPA cleans up after itself",
    items: [
      {
        icon: "trash",
        title: "Delete models you no longer use",
        summary: "Each model takes 1.3 to 5.7 GB. The Model page can now delete one you don't use, with its vision file and unfinished downloads. It shows how much space that frees and asks first. Files in your own folders stay.",
        tab: "model",
        action: "Model",
      },
      {
        icon: "refresh",
        title: "Updates leave nothing behind",
        summary: "SPA deletes the installer of an update, copies of its AI engine that an older version downloaded, and downloads that were cut off.",
      },
      {
        icon: "shield",
        title: "Uninstalling removes all you choose",
        summary: "Automations, reminders, the Inbox and learned steps now go with your chats, and shortcuts with your settings. Before, they stayed on the computer.",
      },
    ],
  },
  {
    version: "0.4.2",
    date: "2026-12-25",
    headline: "Steadier with websites, apps and long tasks",
    items: [
      {
        icon: "globe",
        title: "Better with websites",
        summary: "SPA reads long pages with up to 2,000 controls, uses lists that suggest entries, date fields and switches, and says for each field whether it worked. A choice that deletes or pays always asks.",
        tab: "browser",
        action: "Browser",
      },
      {
        icon: "person",
        title: "An agent profile for forms",
        summary: "Save your name, address, phone and other details once. SPA fills them in after you allow it for that site and task, and the model sees only names such as “(your email)”. The browser remembers typed text, as usual, until you clear its data.",
        tab: "browser",
        action: "Agent profile",
      },
      {
        icon: "list",
        title: "Stopped tasks keep their work",
        summary: "When a task reaches a limit, fails or is stopped, SPA says what is done and what is uncertain, and remembers it for your next message. If the local model crashes, SPA starts it again.",
      },
      {
        icon: "monitor",
        title: "Better with apps",
        summary: "SPA types into windows without a text field, such as calculators, finds the dialog that blocks a window, and notices when typed text did not go in.",
        tab: "computer",
        action: "Computer use",
      },
      {
        icon: "plug",
        title: "Sign in with your own app",
        summary: "Connect Gmail, Google Drive, Slack and other services with your own client ID and secret, or use a service account. When a sign-in ends during a task, the chat offers a button to sign in again.",
        tab: "mcp",
        action: "MCP servers",
      },
      {
        icon: "shield",
        title: "Check a skill before you trust it",
        summary: "Read the exact files of an imported skill, hidden characters included, then trust it. A skill whose files changed needs a new check. Skills you imported earlier show “Not checked” until you do.",
        tab: "skills",
        action: "Skills",
      },
      {
        icon: "check",
        title: "Fixes",
        summary: "Approval cards in the small window keep their buttons in view. A file name typed over an old one is no longer doubled. A service whose first connection broke connects again.",
      },
    ],
  },
  {
    version: "0.4.1",
    date: "2026-12-24",
    headline: "Approvals no setting removes, and a log that keeps less",
    items: [
      {
        icon: "shield",
        title: "Some things always ask",
        summary: "Payments, running code and startup files now ask every time, even for a tool set to Never ask. Never ask still covers deleting and overwriting, as long as the old file goes to the Recycle Bin and the chat has read no outside text.",
        tab: "tools",
        action: "Tool permissions",
      },
      {
        icon: "folder",
        title: "SPA asks before it reads outside your folders",
        summary: "One question per folder and task. A file you typed or attached needs none. Files that often hold keys, such as .env, ask every time, and password stores and browser profiles stay off-limits.",
        tab: "folders",
        action: "Approvals & folders",
      },
      {
        icon: "list",
        title: "An activity log that keeps less",
        summary: "It keeps what SPA did and decided, not the text of your files, pages or commands. Entries go after 30 days, or when you choose, and you can clear them. SPA also hides keys in older activity and chats once.",
        tab: "activity",
        action: "Activity log",
      },
      {
        icon: "check",
        title: "Straight answers about what was sent",
        summary: "SPA now tells apart a form that was sent, one the site refused and one it can't be sure about, and it doesn't send again when the first try may have gone through.",
      },
      {
        icon: "monitor",
        title: "SPA's settings are yours to press",
        summary: "When SPA works in your apps, it now stays out of its own windows: settings, chats and approval cards.",
        tab: "computer",
        action: "Computer use",
      },
      {
        icon: "cpu",
        title: "Less memory while you use it",
        summary: "The local model could keep up to 8 GB of old prompts in memory. The limit now fits the model and your PC: at most 1 GB on a PC with 8 GB. Updates also clear the program files of the version before.",
        tab: "model",
        action: "Model",
      },
    ],
  },
  {
    version: "0.4.0",
    date: "2026-12-15",
    headline: "Control center, Automations, MCP Marketplace & SPA's own pointer",
    items: [
      {
        icon: "sparkle",
        title: "Control center, Summon anywhere & richer chat",
        summary: "Press your Summon shortcut from any app to start a fresh chat right at your cursor, resize the chat pop-up freely, inspect collapsible thinking and tool steps, read clean Markdown formatting, undo recent changes in one click, and enjoy new companion animations.",
        tab: "character",
        action: "Open Character",
      },
      {
        icon: "bell",
        title: "Automations, reminders & Inbox",
        summary: "Ask SPA to watch folders, files, websites, or connected apps on a schedule, set quick reminders, and review updates or queued actions in your Inbox whenever you're ready.",
        tab: "watches",
        action: "Open Automations",
      },
      {
        icon: "plug",
        title: "One-click MCP Marketplace, logos & tools explorer",
        summary: "Browse ready-to-use integrations and search the MCP registry inside Settings, connect with a redesigned OAuth flow, see server icons and full tool lists, and stay connected with automatic OAuth refresh and reconnect.",
        tab: "mcp",
        action: "Open MCP",
      },
      {
        icon: "monitor",
        title: "SPA's own pointer & smoother app control",
        summary: "Watch SPA work with its own pixel-art pointer without ever moving your mouse. SPA also fills whole forms in one go, finds Microsoft Store apps, and switches to already-open windows.",
        tab: "computer",
        action: "Computer use",
      },
      {
        icon: "keyboard",
        title: "Customizable shortcuts & grouped Settings",
        summary: "Rebind Summon, Stop everything, Settings search, panel close, and send key from one page — and navigate Settings faster with expandable grouped sections.",
        tab: "shortcuts",
        action: "Open Shortcuts",
      },
      {
        icon: "bolt",
        title: "Smarter thinking, adaptive learning & lighter standby",
        summary: "SPA spends extra thought only on tricky steps, adapts from completed multi-step tasks without bloating context, can step up to a stronger local model when needed, and rests lightly in memory while idle.",
        tab: "effort",
        action: "Thinking & standby",
      },
      {
        icon: "tools",
        title: "Technical improvements & bug fixes",
        summary: "Includes stronger service-task routing, cleaner approval cards, verified MCP action receipts, and many under-the-hood improvements for faster, more reliable everyday tasks.",
      },
    ],
  },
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
  return LATEST_RELEASE.version || (coreVersion ?? "").trim();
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
