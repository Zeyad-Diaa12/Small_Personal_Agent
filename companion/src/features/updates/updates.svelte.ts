// New versions of SPA (ADR-0052): one shared state per window, the once-a-day check, and the
// user's own Install. Nothing downloads until the user presses Install and restart.

import {
  onUpdateProgress,
  onUpdateStatus,
  updateCheck,
  updateInstall,
  updateStatus,
  type UpdateProgress,
  type UpdateStatus,
} from "../../platform/updates";

const CHECKED_KEY = "spa.update.checked";
const DISMISSED_KEY = "spa.update.dismissed";
const OPEN_TAB_KEY = "spa.settings.open-tab";
const DAY_MS = 24 * 60 * 60 * 1000;

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage unavailable: the check simply runs again next start */
  }
}

/** When SPA last asked the update feed, in this or any of its windows. */
export function lastChecked(): Date | null {
  const t = Number(read(CHECKED_KEY));
  return t > 0 ? new Date(t) : null;
}

/** Ask the Settings window to open on a page (read once, by SettingsWindow). */
export function requestSettingsTab(tab: string): void {
  write(OPEN_TAB_KEY, tab);
}
export function consumeSettingsTab(): string | null {
  const tab = read(OPEN_TAB_KEY);
  if (tab) {
    try {
      localStorage.removeItem(OPEN_TAB_KEY);
    } catch {
      /* ignore */
    }
  }
  return tab;
}

class Updates {
  status = $state<UpdateStatus | null>(null);
  progress = $state<UpdateProgress | null>(null);
  checking = $state(false);
  checkedAt = $state<Date | null>(lastChecked());
  dismissed = $state(read(DISMISSED_KEY) ?? "");
  #started = false;

  /** A newer version the user has not dismissed in the chat. */
  get offer(): string | null {
    const v = this.status?.version;
    return v && v !== this.dismissed ? v : null;
  }

  get installing(): boolean {
    return this.progress?.state === "downloading" || this.progress?.state === "installing";
  }

  /** Load this run's last result and follow the shell's events. Safe to call more than once. */
  async start(): Promise<void> {
    if (this.#started) return;
    this.#started = true;
    await onUpdateStatus((s) => {
      this.status = s;
      this.checkedAt = lastChecked();
    });
    await onUpdateProgress((p) => (this.progress = p));
    this.status = await updateStatus().catch(() => null);
  }

  /** Ask the feed now. The user's Check now, and the daily check. */
  async check(): Promise<UpdateStatus | null> {
    this.checking = true;
    try {
      const s = await updateCheck();
      this.status = s;
      return s;
    } catch (e) {
      const current = this.status?.current ?? "";
      this.status = { current, version: null, notes: "", date: null, error: String((e as Error)?.message ?? e) };
      return null;
    } finally {
      write(CHECKED_KEY, String(Date.now()));
      this.checkedAt = lastChecked();
      this.checking = false;
    }
  }

  /** The daily check: only when the user left it on, and a day has passed since the last one. */
  async checkIfDue(enabled: boolean): Promise<void> {
    if (!enabled || this.checking) return;
    const last = lastChecked();
    if (last && Date.now() - last.getTime() < DAY_MS) return;
    await this.check();
  }

  dismiss(): void {
    const v = this.status?.version;
    if (!v) return;
    this.dismissed = v;
    write(DISMISSED_KEY, v);
  }

  /** The user pressed Install and restart. SPA closes and the installer takes over. */
  async install(): Promise<void> {
    this.progress = { state: "downloading", done: 0, total: null };
    try {
      await updateInstall();
    } catch (e) {
      this.progress = { state: "failed", done: 0, total: null, error: String((e as Error)?.message ?? e) };
    }
  }
}

export const updates = new Updates();
