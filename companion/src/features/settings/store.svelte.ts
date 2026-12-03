// The settings being edited: loaded from the core, changed by the pages, saved on demand.
// Only the user changes settings, here (ADR-0012 §7); the core validates and saves them.

import { core } from "../../core/client.svelte";
import { look } from "../character/look.svelte";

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

  async refresh(): Promise<void> {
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
  }

  async loadTools(): Promise<void> {
    this.tools = (await core.request("tools.list")).tools;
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
