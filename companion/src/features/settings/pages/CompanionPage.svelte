<script lang="ts">
  // How the character behaves: when and where it sleeps, its size, and the gestures.
  import { emit } from "@tauri-apps/api/event";
  import { untrack } from "svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const dirty = $derived(store.dirty);

  const SLEEP = [0, 1, 2, 5, 10, 15, 30];
  const CORNERS: [string, string][] = [
    ["top-left", "Top left"], ["top-right", "Top right"], ["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"],
  ];
  // "Custom" is shown when the saved value is not one of the presets.
  let customSleep = $state(untrack(() => !SLEEP.includes(store.s.companion.sleep_after_minutes)));
</script>

<section class="panel">
  <h2><Icon name="moon" size={14} /> Sleep</h2>
  <div class="field stack">
    <div class="lbl"><b>Go to sleep after</b><small>When you haven't touched SPA for this long. It never sleeps while working or waiting for your approval.</small></div>
    <div class="seg" role="radiogroup" aria-label="Go to sleep after">
      {#each SLEEP as m}
        <button role="radio" aria-checked={!customSleep && s.companion.sleep_after_minutes === m} class:on={!customSleep && s.companion.sleep_after_minutes === m}
          onclick={() => { customSleep = false; s.companion.sleep_after_minutes = m; }}>{m === 0 ? "Never" : `${m} min`}</button>
      {/each}
      <button role="radio" aria-checked={customSleep} class:on={customSleep} onclick={() => (customSleep = true)}>Custom</button>
    </div>
    {#if customSleep}
      <label class="custom">
        <input type="number" min="1" max="240" step="1" bind:value={s.companion.sleep_after_minutes} aria-label="Minutes before sleeping" />
        <span>minutes <small>(1 to 240)</small></span>
      </label>
    {/if}
  </div>
  <div class="field">
    <div class="lbl"><b>Where it sleeps</b><small>It walks there, climbs into its bed with a goodnight word and dims a little. In a bottom corner the bed stands on the taskbar. Click it to wake it.</small></div>
    <div class="screen" role="radiogroup" aria-label="Where it sleeps">
      <div class="display">
        {#each CORNERS as [id, name]}
          <button class="corner {id}" role="radio" aria-checked={s.companion.sleep_corner === id} aria-label={name} title={name}
            class:on={s.companion.sleep_corner === id} onclick={() => (s.companion.sleep_corner = id)}><i></i></button>
        {/each}
        <button class="stay" role="radio" aria-checked={s.companion.sleep_corner === "stay"} class:on={s.companion.sleep_corner === "stay"}
          onclick={() => (s.companion.sleep_corner = "stay")}>Stay where it is</button>
        <span class="taskbar"></span>
      </div>
      <span class="stand"></span>
    </div>
  </div>
  <div class="field">
    <div class="lbl"><b>Try it</b><small>{dirty ? "Save first, then try it." : "Sends the character to sleep now."}</small></div>
    <button disabled={dirty} onclick={() => emit("sleep-now")}><Icon name="moon" size={12} /> Sleep now</button>
  </div>
</section>

<section class="panel">
  <h2><Icon name="face" size={14} /> Character</h2>
  <div class="field">
    <div class="lbl"><b>Size</b><small>Pixel art is shown at whole sizes so it stays crisp.</small></div>
    <div class="seg" role="radiogroup" aria-label="Size">
      {#each [2, 3] as k}
        <button role="radio" aria-checked={s.companion.scale === k} class:on={s.companion.scale === k} onclick={() => (s.companion.scale = k)}>{k === 2 ? "Small" : "Large"}</button>
      {/each}
    </div>
  </div>
</section>

<section class="panel">
  <h2><Icon name="info" size={14} /> Playing with it</h2>
  <ul class="gestures">
    <li><kbd>Click</kbd><span>pokes it, or makes it giggle</span></li>
    <li><kbd>Double-click</kbd><span>opens or closes the chat</span></li>
    <li><kbd>Three quick clicks</kbd><span>a pat on the head</span></li>
    <li><kbd>Lots of clicks</kbd><span>makes it dizzy</span></li>
    <li><kbd>Drag</kbd><span>picks it up (it kicks and flails until you let go); the chat follows to the side facing the middle of the screen</span></li>
    <li><kbd>Right-click</kbd><span>menu: chat, sleep, settings, quit</span></li>
    <li><kbd>Esc</kbd><span>hides the chat</span></li>
  </ul>
  <p class="note">These only answer your mouse. What the character does on its own always shows what the agent is really doing.</p>
</section>

<style>
  /* the corner picker: a tiny pixel monitor */
  .screen { display: flex; flex-direction: column; align-items: center; }
  .display { position: relative; width: 236px; height: 140px; background: #2a3858; border: 4px solid var(--navy); box-shadow: inset 0 0 0 2px #3b4c74; }
  .taskbar { position: absolute; left: 0; right: 0; bottom: 0; height: 12px; background: var(--night); }
  .stand { width: 46px; height: 10px; background: var(--navy); box-shadow: 0 6px 0 -2px var(--navy); }
  .corner { position: absolute; width: 42px; height: 34px; padding: 0; border: 2px dashed rgba(244, 236, 216, 0.35); background: transparent; }
  .corner i { position: absolute; inset: 9px 13px; background: rgba(244, 236, 216, 0.3); }
  .corner:hover:not(.on) { border-color: var(--gold-soft); }
  .corner.on { border: 2px solid var(--gold); background: rgba(227, 168, 50, 0.18); }
  .corner.on i { background: var(--gold); }
  .top-left { top: 6px; left: 6px; } .top-right { top: 6px; right: 6px; }
  .bottom-left { bottom: 14px; left: 6px; } .bottom-right { bottom: 14px; right: 6px; }
  .bottom-left i, .bottom-right i { inset: 14px 13px 4px; }
  .stay { position: absolute; left: 50%; top: 50%; translate: -50% -60%; font-size: 11px; padding: 4px 8px; background: transparent; color: var(--cream); border: 2px dashed rgba(244, 236, 216, 0.35); }
  .stay.on { border: 2px solid var(--gold); color: var(--gold); background: rgba(227, 168, 50, 0.18); }
  .stay:hover:not(.on) { background: rgba(244, 236, 216, 0.08); }
  .gestures { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 8px; }
  .gestures li { display: grid; grid-template-columns: 150px 1fr; gap: 12px; align-items: baseline; font-size: 13px; }
</style>
