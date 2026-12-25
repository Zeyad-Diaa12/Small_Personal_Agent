// The settings being edited: loaded from the core, changed by the pages, saved on demand or
// applied immediately via `settings.patch` (ADR-0012 §7, Wave 2A/2B).

import { core } from "../../core/client.svelte";
import { look } from "../character/look.svelte";
import { createCoalescedLoader } from "./mcp/mcpLogic";
import { reconcileConnectedServer } from "./mcp/ownApp";

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Copy only the keys named in `patch` from authoritative `source` into `target`. */
function applyPatchedKeys(target: any, source: any, patch: Record<string, unknown>): void {
  if (!isPlainObject(target) || !isPlainObject(source)) return;
  for (const key of Object.keys(patch)) {
    const pv = patch[key];
    const sv = source[key];
    if (isPlainObject(pv) && isPlainObject(sv)) {
      if (!isPlainObject(target[key])) target[key] = {};
      applyPatchedKeys(target[key], sv, pv);
    } else if (sv !== undefined) {
      target[key] = structuredClone(sv);
    }
  }
}

export class SettingsStore {
  /** The settings as edited (null until loaded). */
  s = $state<any>(null);
  /** The last saved settings, as JSON, to tell whether anything changed. */
  original = $state("");
  tools = $state<any[]>([]);
  coreState = $state<any>(null);
  toast = $state("");
  error = $state("");
  loadError = $state("");
  loading = $state(false);
  conflict = $state(false);
  #revision = "";
  #toastTimer: ReturnType<typeof setTimeout> | undefined;
  saving = $state(false);
  /** The row a link asked for, for a page that has to open something to show it. */
  anchor = $state<string | null>(null);

  dirty = $derived(this.s !== null && JSON.stringify(this.s) !== this.original);

  async load(): Promise<void> {
    if (this.loading) return;
    this.loading = true;
    this.loadError = "";
    try {
      const snap = await core.request("settings.snapshot");
      this.#accept(snap);
      this.coreState = await core.request("state.get");
      await this.loadTools();
    } catch (e) {
      this.loadError = String((e as Error).message);
    } finally {
      this.loading = false;
    }
  }

  #accept(snap: { settings: any; revision: string }): void {
    this.s = snap.settings;
    this.original = JSON.stringify(snap.settings);
    this.#revision = snap.revision;
    this.conflict = false;
    this.error = "";
    look.set(snap.settings.companion?.appearance);
  }

  #refreshCoalesced = createCoalescedLoader(async () => {
    try {
      const snap = await core.request("settings.snapshot");
      if (this.saving) return;
      if (this.dirty) {
        this.conflict = snap.revision !== this.#revision;
      } else {
        this.#accept(snap);
      }
    } catch (e) {
      this.loadError = String((e as Error).message);
    }
  });

  #loadToolsCoalesced = createCoalescedLoader(async () => {
    this.tools = (await core.request("tools.list")).tools;
  });

  /** Load the settings again. `announced` is the revision a `settings.changed` event names:
   * nothing is asked when this page holds it already, as after its own save. */
  async refresh(announced = ""): Promise<void> {
    if (announced && announced === this.#revision) return;
    await this.#refreshCoalesced();
  }

  async loadTools(): Promise<void> {
    await this.#loadToolsCoalesced();
  }

  /** Instantly apply a partial settings update via `settings.patch` without deadlocking
   * on unrelated dirty edits in other tabs. */
  async patch(partial: Record<string, unknown>, message = "Saved"): Promise<boolean> {
    if (!core.connected) {
      this.error = "Core is disconnected.";
      return false;
    }
    this.saving = true;
    this.error = "";
    try {
      const snap = await core.patchSettings(partial);
      if (!this.dirty || !this.s) {
        this.#accept(snap);
      } else {
        const base = JSON.parse(this.original);
        applyPatchedKeys(base, snap.settings, partial);
        applyPatchedKeys(this.s, snap.settings, partial);
        this.original = JSON.stringify(base);
        // Adopt the new revision only when this patch was the sole change since the page
        // loaded. Otherwise something else changed (the approval mode in the chat header,
        // another window): keep the old revision so Save is refused, not silently reverted.
        if (snap.previous_revision === this.#revision) {
          this.#revision = snap.revision;
        } else {
          this.conflict = true;
        }
        look.set(snap.settings.companion?.appearance);
      }
      this.flash(message);
      return true;
    } catch (e) {
      this.error = String((e as Error).message ?? e);
      return false;
    } finally {
      this.saving = false;
    }
  }

  /** Save one updated server row in `mcp_servers` without sending or wiping other rows' edits. */
  async saveOneMcpServer(serverId: string, toSend: any[], message = "Saved"): Promise<boolean> {
    if (!core.connected || !this.s) {
      this.error = "Core is disconnected.";
      return false;
    }
    this.saving = true;
    this.error = "";
    try {
      const snap = await core.patchSettings({ mcp_servers: toSend });
      const saved = (snap.settings?.mcp_servers ?? []).find((r: any) => r.id === serverId);
      if (saved) {
        const base = JSON.parse(this.original);
        const rec = reconcileConnectedServer(this.s, base, serverId, saved, (u) => u.trim());
        this.s = rec.nextDraft;
        this.original = JSON.stringify(rec.nextOriginal);
        if (snap.previous_revision === this.#revision) {
          this.#revision = snap.revision;
          this.conflict = false;
        } else {
          this.conflict = true;
        }
      }
      this.flash(message);
      return true;
    } catch (e) {
      this.error = String((e as Error).message ?? e);
      return false;
    } finally {
      this.saving = false;
    }
  }

  /** Take over servers that `mcp.connect` saved. Edits the user has not saved yet stay, and only
   * they make a change elsewhere a conflict. */
  async syncSavedServers(serverIds: string[], normUrl: (url: string) => string): Promise<void> {
    try {
      const snap = await core.request("settings.snapshot");
      if (this.saving || !this.s) return;
      let draft = this.s;
      let base = JSON.parse(this.original);
      for (const id of serverIds) {
        const saved = (snap.settings?.mcp_servers ?? []).find((r: any) => r.id === id);
        if (!saved) continue;
        const rec = reconcileConnectedServer(draft, base, id, saved, normUrl);
        draft = rec.nextDraft;
        base = rec.nextOriginal;
      }
      if (JSON.stringify(draft) === JSON.stringify(base)) {
        this.#accept(snap);
        return;
      }
      this.s = draft;
      this.original = JSON.stringify(base);
      this.conflict = snap.revision !== this.#revision;
    } catch (e) {
      this.loadError = String((e as Error).message);
    }
  }
  async save(): Promise<void> {
    this.saving = true;
    try {
      const snap = await core.request("settings.set", {
        settings: $state.snapshot(this.s), revision: this.#revision,
      });
      this.#accept(snap);
      this.flash("Settings saved");
    } catch (e) {
      this.error = String((e as Error).message);
    } finally {
      this.saving = false;
      await this.refresh();
      await this.loadTools().catch(() => {});
    }
  }

  discard(): void {
    this.s = JSON.parse(this.original);
    if (this.conflict) void this.load();
    this.error = "";
  }

  flash(t: string): void {
    this.toast = t;
    clearTimeout(this.#toastTimer);
    this.#toastTimer = setTimeout(() => (this.toast = ""), 2600);
  }
}
