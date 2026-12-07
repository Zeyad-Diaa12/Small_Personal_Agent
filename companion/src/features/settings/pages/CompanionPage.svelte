<script lang="ts">
  // How the character behaves: when and where it sleeps, its size, and the gestures.
  import { emit } from "@tauri-apps/api/event";
  import { untrack } from "svelte";
  import type { CompanionPrefs } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import Sprite from "../../character/Sprite.svelte";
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
  const opacity = $derived(s.companion.opacity ?? 100);
  const CHATTER: [CompanionPrefs["chatter"], string][] = [["off", "Never"], ["sometimes", "Sometimes"], ["often", "Often"]];
  const chatter = $derived(s.companion.chatter ?? "sometimes");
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
  <div class="field stack">
    <div class="lbl"><b>Opacity · {opacity}%</b><small>See-through so it stays out of the way. It turns solid when your mouse is on it or you carry it.</small></div>
    <div class="fade">
      <span class="peek" aria-hidden="true"><span style="opacity:{opacity / 100}"><Sprite anim="idle" scale={1} look={s.companion.appearance} /></span></span>
      <input type="range" min="30" max="100" step="5" value={opacity}
        oninput={(e) => (s.companion.opacity = Number(e.currentTarget.value))} aria-label="Opacity, in percent" />
    </div>
  </div>
  <div class="field">
    <div class="lbl"><b>Says things</b><small>Little lines when you click it, carry it or leave it be. Never about work it isn't doing.</small></div>
    <div class="seg" role="radiogroup" aria-label="Says things">
      {#each CHATTER as [id, label]}
        <button role="radio" aria-checked={chatter === id} class:on={chatter === id} onclick={() => (s.companion.chatter = id)}>{label}</button>
      {/each}
    </div>
  </div>
</section>

<section class="panel">
  <h2><Icon name="info" size={14} /> Playing with it</h2>
  <ul class="gestures">
    <li><kbd>Click</kbd><span>a surprise each time: a poke, a giggle, a jump, a laugh, a cheer or hearts</span></li>
    <li><kbd>Double-click</kbd><span>opens or closes the chat</span></li>
    <li><kbd>Three quick clicks</kbd><span>a pat on the head</span></li>
    <li><kbd>Lots of clicks</kbd><span>makes it dizzy</span></li>
    <li><kbd>Drag</kbd><span>picks it up: some days it flails, some days it enjoys the ride. The chat follows to the side facing the middle of the screen</span></li>
    <li><kbd>Right-click</kbd><span>menu: chat, sleep, settings, quit</span></li>
    <li><kbd>Esc</kbd><span>hides the chat</span></li>
  </ul>
  <p class="note">These only answer your mouse. What the character does on its own always shows what the agent is really doing.</p>
</section>

<style>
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
    flex: none; width: 64px; height: 56px; display: grid; place-items: end center; overflow: hidden;
    border: 2px solid var(--navy);
    background: repeating-linear-gradient(135deg, #2f6f7d 0 8px, #2a3858 8px 16px);
  }
  .peek > span { display: block; transition: opacity 120ms linear; }
  .gestures { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 0; }
  .gestures li { display: grid; grid-template-columns: 152px 1fr; gap: 12px; align-items: baseline; font-size: 13px; padding: 8px 0; border-top: 2px solid var(--cream); }
  .gestures li:first-child { border-top: 0; padding-top: 2px; }
</style>
