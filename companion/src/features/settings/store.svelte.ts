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
  hw = $state<any>(null);
  family = $state<"qwen" | "gemma">("qwen");
  toast = $state("");
  saving = $state(false);

  dirty = $derived(this.s !== null && JSON.stringify(this.s) !== this.original);

  async load(): Promise<void> {
    const got = await core.request("settings.get");
    this.s = got;
    this.original = JSON.stringify(got);
    look.set(got.companion?.appearance);
    this.family = String(got.model.alias).startsWith("gemma") ? "gemma" : "qwen";
    this.coreState = await core.request("state.get");
    await Promise.all([this.loadTools(), this.loadHardware()]);
  }

  async loadTools(): Promise<void> {
    this.tools = (await core.request("tools.list")).tools;
  }

  async loadHardware(): Promise<void> {
    // The vision choices as edited, so the setups' memory needs follow them before saving.
    const vision = $state.snapshot(this.s?.model?.vision ?? {});
    this.hw = await core.request("system.profiles", { family: this.family, vision }).catch(() => null);
  }

  async setFamily(f: "qwen" | "gemma"): Promise<void> {
    this.family = f;
    await this.loadHardware();
  }

  async save(): Promise<void> {
    this.saving = true;
    try {
      const got = await core.request("settings.set", { settings: $state.snapshot(this.s) });
      this.s = got;
      this.original = JSON.stringify(got);
      look.set(got.companion?.appearance);
      this.flash("Saved");
      await this.loadTools();
    } catch (e) {
      this.flash(String((e as Error).message));
    } finally {
      this.saving = false;
    }
  }

  discard(): void {
    this.s = JSON.parse(this.original);
  }

  flash(t: string): void {
    this.toast = t;
    setTimeout(() => (this.toast = ""), 2400);
  }
}
