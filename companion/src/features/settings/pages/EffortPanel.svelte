<script lang="ts">
  // Effort & Standby settings (ADR-0056, ADR-0058).
  // Changes apply immediately via `store.patch(...)` so they never deadlock on unrelated edits.
  import { untrack } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { EffortMode } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import ResourceStrip from "../../hud/ResourceStrip.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  const EFFORT_MODES: [EffortMode, string, string][] = [
    ["off", "Off", "Fastest replies. Never thinks deeper and never switches models."],
    ["auto", "Auto", "No deeper thinking yet. When a task keeps failing, SPA can finish it with a stronger model you have already downloaded."],
    ["always", "Always", "Uses deeper thinking on every step. Slower, sometimes more thorough."],
  ];

  const UNLOAD_PRESETS = [0, 5, 10, 15, 30, 60];
  // The core's default and limit (config/settings.py: DEFAULT_IDLE_UNLOAD, MAX_IDLE_UNLOAD).
  const DEFAULT_UNLOAD = 15;
  const MAX_UNLOAD = 24 * 60;
  const effortMode = $derived<EffortMode>(
    s.effort_mode === "off" || s.effort_mode === "always" ? s.effort_mode : "auto",
  );
  const idleMinutes = $derived<number>(
    typeof s.idle_unload_minutes === "number" ? s.idle_unload_minutes : DEFAULT_UNLOAD,
  );
  let customUnload = $state(
    untrack(() => !UNLOAD_PRESETS.includes(typeof store.s?.idle_unload_minutes === "number" ? store.s.idle_unload_minutes : DEFAULT_UNLOAD)),
  );
  let customMinutes = $state(
    untrack(() => (typeof store.s?.idle_unload_minutes === "number" && store.s.idle_unload_minutes > 0 ? store.s.idle_unload_minutes : DEFAULT_UNLOAD)),
  );
  let warming = $state(false);

  async function setEffort(mode: EffortMode): Promise<void> {
    if (mode === effortMode) return;
    await store.patch({ effort_mode: mode }, "Effort mode saved");
  }

  async function setUnload(minutes: number): Promise<void> {
    customUnload = false;
    const clamped = Math.max(0, Math.min(MAX_UNLOAD, Math.round(minutes)));
    await store.patch({ idle_unload_minutes: clamped }, "Standby timer saved");
  }

  async function applyCustomUnload(): Promise<void> {
    const clamped = Math.max(1, Math.min(MAX_UNLOAD, Math.round(customMinutes || DEFAULT_UNLOAD)));
    customMinutes = clamped;
    await store.patch({ idle_unload_minutes: clamped }, "Standby timer saved");
  }

  async function wakeNow(): Promise<void> {
    warming = true;
    try {
      await core.warmModel();
      store.flash("Waking local model");
    } catch (e) {
      store.error = String((e as Error).message ?? e);
    } finally {
      warming = false;
    }
  }
</script>

<section class="panel">
  <h2><Icon name="bolt" size={14} /> Adaptive thinking effort</h2>
  <p class="note top">
    Deeper thinking can help on hard tasks but makes every step slower. Auto will raise it only where it was measured to help, and no model has been measured yet.
  </p>
  <div class="field stack">
    <div class="lbl">
      <b>Effort mode</b>
      <small>{EFFORT_MODES.find(([id]) => id === effortMode)?.[2]}</small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Adaptive thinking effort">
      {#each EFFORT_MODES as [id, label]}
        <button
          type="button"
          role="radio"
          aria-checked={effortMode === id}
          class:on={effortMode === id}
          disabled={store.saving}
          onclick={() => setEffort(id)}
        >
          {label}
        </button>
      {/each}
    </div>
  </div>
</section>

<section class="panel">
  <h2><Icon name="moon" size={14} /> RAM-saving standby</h2>
  <p class="note top">
    After SPA sits idle for this long, it unloads the local model from RAM and VRAM so SPA stays lightweight in standby (under 200 MB). Sending any message or opening Summon warms it right back up.
  </p>

  <div class="res-box">
    <ResourceStrip active={true} />
    {#if core.standby}
      <div class="wake-row">
        <span class="note top">The local model is currently unloaded to free memory.</span>
        <button type="button" class="primary" disabled={warming || !core.connected} onclick={wakeNow}>
          <Icon name="play" size={11} /> {warming ? "Warming…" : "Wake model now"}
        </button>
      </div>
    {/if}
  </div>

  <div class="field">
    <div class="lbl">
      <b>Free memory when idle</b>
      <small>
        {idleMinutes === 0
          ? "Never unloads automatically — keeps the local model hot in memory."
          : `Unloads after ${idleMinutes} ${idleMinutes === 1 ? "minute" : "minutes"} of inactivity.`}
      </small>
    </div>
    <select
      aria-label="Free memory when idle"
      value={customUnload ? "custom" : String(idleMinutes)}
      disabled={store.saving}
      onchange={(e) => {
        const v = e.currentTarget.value;
        if (v === "custom") customUnload = true;
        else void setUnload(Number(v));
      }}
    >
      {#each UNLOAD_PRESETS as m (m)}
        <option value={String(m)}>{m === 0 ? "Never" : `After ${m} min`}</option>
      {/each}
      <option value="custom">Custom…</option>
    </select>
    {#if customUnload}
      <form
        class="inline span-all"
        onsubmit={(e) => {
          e.preventDefault();
          void applyCustomUnload();
        }}
      >
        <label class="custom">
          <input type="number" min="1" max={MAX_UNLOAD} step="1" bind:value={customMinutes} aria-label="Standby timeout in minutes" />
          <span>minutes <small>(1 to {MAX_UNLOAD}, a full day)</small></span>
        </label>
        <button type="submit" class="primary" disabled={store.saving}>Apply</button>
      </form>
    {/if}
  </div>
</section>

<style>
  .span-all { grid-column: 1 / -1; }
  select { min-width: 140px; }
  .res-box {
    margin-top: 12px;
    border: 2px solid var(--line);
    background: var(--paper);
  }
  .wake-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding: 10px 12px;
  }
</style>
