<script lang="ts">
  // How the character behaves: what a Summon does (its keys live in Settings › Shortcuts,
  // ADR-0062), sleep, size, opacity and chatter. Every control here saves at once.
  import { emit } from "@tauri-apps/api/event";
  import { untrack } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { CompanionPrefs } from "../../../core/types";
  import { displayCombo, shortcuts } from "../../../platform/shortcuts.svelte";
  import { setSummonOptions } from "../../../platform/window";
  import Icon from "../../../ui/Icon.svelte";
  import Sprite from "../../character/Sprite.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store, onopen }: { store: SettingsStore; onopen?: (target: string) => void } = $props();
  const s = $derived(store.s);
  const offline = $derived(!core.connected);

  const SLEEP = [0, 1, 5, 15, 30];
  const CORNERS: [string, string][] = [
    ["top-left", "Top left"], ["top-right", "Top right"], ["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"],
  ];
  const CHATTER: [CompanionPrefs["chatter"], string][] = [["off", "Never"], ["sometimes", "Sometimes"], ["often", "Often"]];

  const sleepAfter = $derived<number>(s.companion.sleep_after_minutes ?? 5);
  // "Custom…" is chosen when the saved value is not one of the listed ones.
  let customSleep = $state(untrack(() => !SLEEP.includes(store.s.companion.sleep_after_minutes)));
  let customDraft = $state(untrack(() => store.s.companion.sleep_after_minutes ?? 5));
  const chatter = $derived(s.companion.chatter ?? "sometimes");
  // The slider moves freely and saves when let go.
  let opacityDraft = $state<number | null>(null);
  const opacity = $derived(opacityDraft ?? s.companion.opacity ?? 100);

  const readSelection = $derived(Boolean(s.companion.summon_read_selection));
  const excludedApps = $derived<string[]>(
    Array.isArray(s.companion.summon_excluded_apps) ? s.companion.summon_excluded_apps : [],
  );
  const openChatOnApproval = $derived(Boolean(s.companion.open_chat_on_approval));
  let newExcluded = $state("");
  let summonError = $state("");

  const summonKeys = $derived(shortcuts.value("summon"));
  const summonBroken = $derived(
    shortcuts.status.summon?.state === "not_working" || shortcuts.status.summon?.state === "none",
  );

  // "Saved" beside the control just changed, for 1.5s.
  let savedKey = $state("");
  let savedTimer: ReturnType<typeof setTimeout> | undefined;
  async function save(key: string, companion: Record<string, unknown>): Promise<boolean> {
    const ok = await store.patch({ companion });
    if (ok) {
      savedKey = key;
      clearTimeout(savedTimer);
      savedTimer = setTimeout(() => (savedKey = ""), 1500);
    }
    return ok;
  }

  async function applySummon(key: string, nextRead: boolean, nextExcluded: string[]): Promise<void> {
    summonError = "";
    try {
      await setSummonOptions(nextRead, nextExcluded);
    } catch {
      /* outside the app; the core value still applies at the next start */
    }
    const ok = await save(key, { summon_read_selection: nextRead, summon_excluded_apps: nextExcluded });
    if (!ok && store.error) summonError = store.error;
  }

  async function addExcluded(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    const val = newExcluded.trim();
    if (!val) return;
    newExcluded = "";
    if (excludedApps.some((x) => x.toLowerCase() === val.toLowerCase())) return;
    await applySummon("excluded", readSelection, [...excludedApps, val]);
  }

  async function removeExcluded(app: string): Promise<void> {
    await applySummon("excluded", readSelection, excludedApps.filter((x) => x !== app));
  }

  function chooseSleep(value: string): void {
    if (value === "custom") {
      customSleep = true;
      customDraft = sleepAfter || 5;
      return;
    }
    customSleep = false;
    void save("sleep", { sleep_after_minutes: Number(value) });
  }

  function saveCustomSleep(): void {
    const m = Math.round(Number(customDraft));
    if (!Number.isFinite(m) || m < 1 || m > 240) return;
    void save("sleep", { sleep_after_minutes: m });
  }
</script>

<h2 class="group">When you summon SPA</h2>
<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Summon keys: {summonKeys ? displayCombo(summonKeys) : "Not set"}{#if summonBroken} · <span class="bad">Not working</span>{/if}</b>
    </div>
    <button type="button" class="textbtn" onclick={() => onopen?.("shortcuts#summon")}>{summonBroken ? "Fix" : "Change"} ›</button>
  </div>

  <div class="field">
    <div class="lbl">
      <b>Read the text you selected</b>
      <small>SPA reads it only when you summon, never stores it, and skips password managers.</small>
    </div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "read" ? "Saved" : ""}</span>
      <Switch
        on={readSelection}
        set={(v) => void applySummon("read", v, excludedApps)}
        label="Read the text you selected"
        disabled={store.saving || offline}
      />
    </div>
  </div>

  {#if readSelection}
    <div class="field stack">
      <div class="lbl">
        <b>Apps SPA never reads from</b>
        <small>Password managers and private windows are always skipped.</small>
      </div>
      <ul class="tags">
        {#each excludedApps as app (app)}
          <li class="mine">
            <code>{app}</code>
            <button type="button" class="x" aria-label={`Remove ${app}`} disabled={offline} onclick={() => removeExcluded(app)}>
              <Icon name="close" size={9} />
            </button>
          </li>
        {:else}
          <li class="none">No apps added.</li>
        {/each}
      </ul>
      <form class="add" onsubmit={addExcluded}>
        <input bind:value={newExcluded} placeholder="App, like notes.exe" aria-label="App to skip" disabled={offline} />
        <button type="submit" class="ghost" disabled={!newExcluded.trim() || store.saving || offline}>Add app</button>
        <span class="tick" aria-live="polite">{savedKey === "excluded" ? "Saved" : ""}</span>
      </form>
    </div>
  {/if}

  <div class="field">
    <div class="lbl">
      <b>Open the chat when SPA needs approval</b>
      <small>Off: approvals show in the small HUD beside the character.</small>
    </div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "approval" ? "Saved" : ""}</span>
      <Switch
        on={openChatOnApproval}
        set={(v) => void save("approval", { open_chat_on_approval: v })}
        label="Open the chat when SPA needs approval"
        disabled={store.saving || offline}
      />
    </div>
  </div>
  {#if summonError}<p class="err" role="alert">{summonError}</p>{/if}
</section>

<h2 class="group">Sleep</h2>
<section class="panel">
  <div class="field">
    <div class="lbl"><b>Go to sleep after</b><small>When you haven't touched SPA for this long. Never while it works or waits for you.</small></div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "sleep" ? "Saved" : ""}</span>
      <select
        aria-label="Go to sleep after"
        value={customSleep ? "custom" : String(sleepAfter)}
        disabled={offline}
        onchange={(e) => chooseSleep(e.currentTarget.value)}
      >
        {#each SLEEP as m (m)}<option value={String(m)}>{m === 0 ? "Never" : `${m} min`}</option>{/each}
        <option value="custom">Custom…</option>
      </select>
    </div>
    {#if customSleep}
      <label class="custom span-all">
        <input type="number" min="1" max="240" step="1" bind:value={customDraft} disabled={offline}
          onchange={saveCustomSleep} aria-label="Minutes before sleeping" />
        <span>minutes <small>(1 to 240)</small></span>
      </label>
    {/if}
  </div>
  <div class="field">
    <div class="lbl"><b>Where it sleeps</b><small>It walks there and climbs into its bed. Click it to wake it.</small></div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "corner" ? "Saved" : ""}</span>
      <div class="screen" role="radiogroup" aria-label="Where it sleeps">
        <div class="display">
          {#each CORNERS as [id, name]}
            <button class="corner {id}" role="radio" aria-checked={s.companion.sleep_corner === id} aria-label={name} title={name}
              class:on={s.companion.sleep_corner === id} disabled={offline} onclick={() => save("corner", { sleep_corner: id })}><i></i></button>
          {/each}
          <button class="stay" role="radio" aria-checked={s.companion.sleep_corner === "stay"} class:on={s.companion.sleep_corner === "stay"}
            disabled={offline} onclick={() => save("corner", { sleep_corner: "stay" })}>Stay where it is</button>
          <span class="taskbar"></span>
        </div>
        <span class="stand"></span>
      </div>
    </div>
  </div>
  <div class="field">
    <div class="lbl"><b>Try it</b><small>Sends the character to sleep now.</small></div>
    <button onclick={() => emit("sleep-now")}><Icon name="moon" size={12} /> Sleep now</button>
  </div>
</section>

<h2 class="group">Size and look</h2>
<section class="panel">
  <div class="field">
    <div class="lbl"><b>Size</b><small>Pixel art is shown at whole sizes so it stays crisp.</small></div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "scale" ? "Saved" : ""}</span>
      <div class="seg" role="radiogroup" aria-label="Size">
        {#each [2, 3] as k (k)}
          <button role="radio" aria-checked={s.companion.scale === k} class:on={s.companion.scale === k} disabled={offline}
            onclick={() => save("scale", { scale: k })}>{k === 2 ? "Small" : "Large"}</button>
        {/each}
      </div>
    </div>
  </div>
  <div class="field stack">
    <div class="lbl"><b>Opacity · {opacity}%</b><small>See-through so it stays out of the way. Solid while your mouse is on it.</small></div>
    <div class="fade">
      <span class="peek" aria-hidden="true"><span style="opacity:{opacity / 100}"><Sprite anim="idle" scale={1} frame="portrait" look={s.companion.appearance} /></span></span>
      <input type="range" min="30" max="100" step="5" value={opacity} disabled={offline}
        oninput={(e) => (opacityDraft = Number(e.currentTarget.value))}
        onchange={async (e) => { await save("opacity", { opacity: Number(e.currentTarget.value) }); opacityDraft = null; }}
        aria-label="Opacity, in percent" />
      <span class="tick" aria-live="polite">{savedKey === "opacity" ? "Saved" : ""}</span>
    </div>
  </div>
</section>

<h2 class="group">Chatter</h2>
<section class="panel">
  <div class="field">
    <div class="lbl"><b>Says things</b><small>Little lines when you click it, carry it or leave it be. Never about work it isn't doing.</small></div>
    <div class="ctl">
      <span class="tick" aria-live="polite">{savedKey === "chatter" ? "Saved" : ""}</span>
      <div class="seg" role="radiogroup" aria-label="Says things">
        {#each CHATTER as [id, label] (id)}
          <button role="radio" aria-checked={chatter === id} class:on={chatter === id} disabled={offline}
            onclick={() => save("chatter", { chatter: id })}>{label}</button>
        {/each}
      </div>
    </div>
  </div>
</section>

<style>
  h2.group { margin: 8px 0 -8px; font-size: 15px; font-weight: 700; line-height: 1.3; color: var(--navy); }
  h2.group:first-child { margin-top: 0; }
  .ctl { display: flex; align-items: center; justify-content: flex-end; gap: 8px; }
  .tick { min-width: 38px; text-align: right; font-size: 11px; font-weight: 700; color: var(--ok-ink); }
  .bad { color: var(--dest-ink); }
  .err { margin: 8px 0 0; color: var(--dest-ink); font-size: 12.5px; }
  .span-all { grid-column: 1 / -1; }
  .add .tick { align-self: center; }
  select { min-width: 120px; }
  /* the corner picker: a tiny pixel monitor */
  .screen { display: flex; flex-direction: column; align-items: center; }
  .display { position: relative; width: 238px; height: 142px; background: var(--navy-2); border: 4px solid var(--navy); box-shadow: inset 0 0 0 2px var(--navy-border); }
  .taskbar { position: absolute; left: 0; right: 0; bottom: 0; height: 12px; background: var(--night); }
  .stand { width: 46px; height: 10px; background: var(--navy); box-shadow: 0 6px 0 -2px var(--navy); }
  .corner { position: absolute; width: 42px; height: 34px; min-height: 34px !important; padding: 0; border: 2px dashed rgba(244, 236, 216, 0.38); background: transparent; box-shadow: none; }
  .corner i { position: absolute; inset: 9px 13px; background: rgba(244, 236, 216, 0.34); }
  .corner:hover:not(.on) { border-color: var(--gold-soft); background: rgba(244, 236, 216, 0.1); box-shadow: none; }
  .corner:active:not(:disabled), .stay:active:not(:disabled) { transform: none; }
  .corner.on { border: 2px solid var(--gold); background: rgba(227, 168, 50, 0.22); }
  .corner.on i { background: var(--gold); }
  .top-left { top: 6px; left: 6px; } .top-right { top: 6px; right: 6px; }
  .bottom-left { bottom: 14px; left: 6px; } .bottom-right { bottom: 14px; right: 6px; }
  .bottom-left i, .bottom-right i { inset: 14px 13px 4px; }
  .stay { position: absolute; left: 50%; top: 50%; translate: -50% -60%; font-size: 11px; min-height: 28px !important; padding: 4px 9px; background: transparent; color: var(--cream); border: 2px dashed rgba(244, 236, 216, 0.4); box-shadow: none; }
  .stay.on { border: 2px solid var(--gold); color: var(--gold-soft); background: rgba(227, 168, 50, 0.22); }
  .stay:hover:not(.on) { border-color: var(--gold-soft); background: rgba(244, 236, 216, 0.12); box-shadow: none; }
  /* opacity: the slider beside the character over a busy little desktop, so the effect shows */
  .fade { display: flex; align-items: center; gap: 14px; }
  .fade input { flex: 1; }
  .peek {
    flex: none; width: 64px; height: 56px; display: grid; place-items: center; overflow: hidden;
    border: 2px solid var(--navy);
    background: repeating-linear-gradient(135deg, #2f6f7d 0 8px, #2a3858 8px 16px);
  }
  .peek > span { display: block; transition: opacity 120ms linear; }
  .fade .tick { min-width: 38px; }
  @container page (max-width: 440px) {
    .ctl { justify-content: flex-start; }
    .ctl .tick { order: 2; text-align: left; }
  }
</style>
