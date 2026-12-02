<script lang="ts">
  // What the character looks like: hairstyle, outfit style, colours and accessories, with a
  // live preview of the unsaved look. Only looks; the agent's states keep their own cues.
  import { onDestroy, untrack } from "svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { Anim } from "../../../core/types";
  import { ACCESSORIES, DEFAULT_LOOK, HAIRSTYLES, normalize, OUTFIT_STYLES, type Appearance, type Slot } from "../../character/appearance";
  import Sprite from "../../character/Sprite.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const look = $derived(s.companion.appearance as Appearance);

  const NAMES: Record<string, string> = {
    tousled: "Tousled", neat: "Neat", bob: "Bob",
    hoodie: "Hoodie", tshirt: "T-shirt", cardigan: "Cardigan", jacket: "Jacket",
    cape: "Cape", hat: "Beanie", scarf: "Scarf", glasses: "Glasses",
  };
  const COLOURS: [Slot, string, string[]][] = [
    ["skin", "Skin", ["#f6cfa8", "#ffe0c4", "#e8b48a", "#c68b5e", "#9c6440", "#6b4329"]],
    ["hair", "Hair", ["#8b4a2b", "#2b2321", "#e8c070", "#b8452a", "#d8d4cc", "#6a4fa0", "#2f7f86"]],
    ["eyes", "Eyes", ["#2b1d1c", "#3d6fb4", "#3f8a4f", "#8a5a2b", "#6b5aa8", "#e3a832"]],
    ["outfit", "Outfit", ["#f1e8d6", "#1f2a44", "#c8443c", "#3f7a4a", "#e3a832", "#6a5c80", "#2f6f7d"]],
    ["trim", "Trim", ["#3d3a4a", "#e3a832", "#f4ecd8", "#a63d2d", "#2f6f7d"]],
    ["pants", "Pants", ["#34313f", "#2c3e66", "#6b5a46", "#c9b48a", "#2f4a3a", "#1c1c22"]],
    ["shoes", "Shoes", ["#f5f3ee", "#2b2b30", "#c8443c", "#e3a832", "#4a6aa8"]],
  ];
  const ACCENT: string[] = ["#4660a0", "#a63d2d", "#3f7a4a", "#e3a832", "#6a5c80", "#1f2a44", "#f4ecd8"];

  const PRESETS: [string, Partial<Appearance>][] = [
    ["Classic", {}],
    ["Night owl", { hairstyle: "neat", outfit_style: "jacket", hair: "#2b2321", eyes: "#e3a832", outfit: "#1f2a44", trim: "#e3a832", pants: "#1c1c22", shoes: "#2b2b30", accessories: ["glasses"] }],
    ["Explorer", { hairstyle: "tousled", outfit_style: "jacket", hair: "#b8452a", outfit: "#3f7a4a", trim: "#e3a832", pants: "#6b5a46", shoes: "#2b2b30", accessories: ["hat", "scarf"], accessory: "#a63d2d" }],
    ["Hero", { hairstyle: "tousled", outfit_style: "tshirt", outfit: "#2c3e66", trim: "#e3a832", pants: "#1c1c22", shoes: "#c8443c", accessories: ["cape"], accessory: "#a63d2d" }],
    ["Cozy", { hairstyle: "bob", outfit_style: "cardigan", hair: "#e8c070", eyes: "#3f8a4f", outfit: "#c8443c", trim: "#f4ecd8", pants: "#2c3e66", accessories: ["scarf"], accessory: "#f4ecd8" }],
  ];

  // The preview shows the draft, a moment after the last change (composing a look takes a frame).
  let preview = $state<Appearance>(untrack(() => normalize($state.snapshot(store.s.companion.appearance))));
  let timer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    const draft = normalize($state.snapshot(look));
    clearTimeout(timer);
    timer = setTimeout(() => (preview = draft), 120);
  });

  const SHOW: [Anim, string][] = [["idle", "Idle"], ["walk", "Walk"], ["thinking", "Thinking"], ["success", "Done"], ["bed", "Asleep"]];
  let shown = $state(0);
  let cycling = $state(true);
  const cycle = setInterval(() => { if (cycling) shown = (shown + 1) % SHOW.length; }, 2600);
  onDestroy(() => { clearInterval(cycle); clearTimeout(timer); });

  function apply(p: Partial<Appearance>) {
    s.companion.appearance = normalize({ ...DEFAULT_LOOK, ...p });
  }
  function toggle(acc: string) {
    const on = new Set(look.accessories);
    if (on.has(acc)) on.delete(acc);
    else on.add(acc);
    look.accessories = ACCESSORIES.filter((a) => on.has(a));
  }
  const pick = <T,>(xs: T[]): T => xs[Math.floor(Math.random() * xs.length)];
  function randomize() {
    const next: Partial<Appearance> = { hairstyle: pick(HAIRSTYLES), outfit_style: pick(OUTFIT_STYLES), accessory: pick(ACCENT) };
    for (const [slot, , swatches] of COLOURS) next[slot] = pick(swatches);
    next.accessories = ACCESSORIES.filter(() => Math.random() < 0.3);
    apply(next);
  }
  const same = (p: Partial<Appearance>) => JSON.stringify(normalize({ ...DEFAULT_LOOK, ...p })) === JSON.stringify(normalize($state.snapshot(look)));
</script>

<div class="layout">
  <section class="panel stage" aria-label="Preview">
    <div class="floor">
      <Sprite anim={SHOW[shown][0]} scale={4} look={preview} />
    </div>
    <div class="seg small" role="radiogroup" aria-label="Preview animation">
      {#each SHOW as [, label], i}
        <button role="radio" aria-checked={shown === i} class:on={shown === i} onclick={() => { shown = i; cycling = false; }}>{label}</button>
      {/each}
    </div>
    <div class="row">
      <button class="ghost" onclick={randomize}><Icon name="refresh" size={12} /> Randomize</button>
      <button class="ghost" onclick={() => apply({})} disabled={same({})}>Reset</button>
    </div>
    <p class="note">The look never changes what SPA does. Its states keep their own signs, such as the wrench or the thought bubble.</p>
  </section>

  <div class="controls">
    <section class="panel">
      <h2><Icon name="face" size={14} /> Looks</h2>
      <div class="presets">
        {#each PRESETS as [name, p]}
          {@const full = normalize({ ...DEFAULT_LOOK, ...p })}
          <button class="preset" class:on={same(p)} aria-pressed={same(p)} onclick={() => apply(p)}>
            <span class="dots" aria-hidden="true">
              {#each [full.hair, full.outfit, full.trim, full.pants] as c}<i style="background:{c}"></i>{/each}
            </span>
            {name}
          </button>
        {/each}
      </div>
      <div class="field stack">
        <div class="lbl"><b>Hairstyle</b></div>
        <div class="seg" role="radiogroup" aria-label="Hairstyle">
          {#each HAIRSTYLES as h}
            <button role="radio" aria-checked={look.hairstyle === h} class:on={look.hairstyle === h} onclick={() => (look.hairstyle = h)}>{NAMES[h] ?? h}</button>
          {/each}
        </div>
      </div>
      <div class="field stack">
        <div class="lbl"><b>Outfit</b></div>
        <div class="seg" role="radiogroup" aria-label="Outfit style">
          {#each OUTFIT_STYLES as o}
            <button role="radio" aria-checked={look.outfit_style === o} class:on={look.outfit_style === o} onclick={() => (look.outfit_style = o)}>{NAMES[o] ?? o}</button>
          {/each}
        </div>
      </div>
    </section>

    <section class="panel">
      <h2><Icon name="shirt" size={14} /> Colours</h2>
      {#each COLOURS as [slot, label, swatches]}
        <div class="colour">
          <b>{label}</b>
          <div class="swatches" role="radiogroup" aria-label="{label} colour">
            {#each swatches as c}
              <button class="sw" role="radio" aria-checked={look[slot] === c} aria-label="{label} {c}" title={c} class:on={look[slot] === c}
                style="--c:{c}" onclick={() => (look[slot] = c)}></button>
            {/each}
            <label class="pick" title="Any colour" class:on={!swatches.includes(look[slot])}>
              <input type="color" value={look[slot]} oninput={(e) => (look[slot] = e.currentTarget.value)} aria-label="Custom {label.toLowerCase()} colour" />
              <span style="--c:{look[slot]}"></span>
            </label>
          </div>
        </div>
      {/each}
    </section>

    <section class="panel">
      <h2><Icon name="plus" size={14} /> Accessories</h2>
      <div class="chips" role="group" aria-label="Accessories">
        {#each ACCESSORIES as acc}
          <button class="chip" aria-pressed={look.accessories.includes(acc)} class:on={look.accessories.includes(acc)} onclick={() => toggle(acc)}>
            {#if look.accessories.includes(acc)}<Icon name="check" size={11} />{/if}{NAMES[acc] ?? acc}
          </button>
        {/each}
      </div>
      <div class="colour">
        <b>Colour</b>
        <div class="swatches" role="radiogroup" aria-label="Accessory colour">
          {#each ACCENT as c}
            <button class="sw" role="radio" aria-checked={look.accessory === c} aria-label="Accessory {c}" title={c} class:on={look.accessory === c}
              style="--c:{c}" onclick={() => (look.accessory = c)}></button>
          {/each}
          <label class="pick" title="Any colour" class:on={!ACCENT.includes(look.accessory)}>
            <input type="color" value={look.accessory} oninput={(e) => (look.accessory = e.currentTarget.value)} aria-label="Custom accessory colour" />
            <span style="--c:{look.accessory}"></span>
          </label>
        </div>
      </div>
      <p class="note">The colour is for the cape, the beanie and the scarf. Glasses keep dark frames.</p>
    </section>
  </div>
</div>

<style>
  .layout { display: grid; grid-template-columns: 264px minmax(0, 1fr); gap: 16px; align-items: start; }
  .stage { position: sticky; top: 0; display: flex; flex-direction: column; align-items: center; gap: 12px; }
  .floor {
    width: 100%; display: grid; place-items: center; padding: 8px 0 0; overflow: hidden;
    background: linear-gradient(to bottom, var(--paper) 0 78%, var(--cream) 78% 100%);
    box-shadow: inset 0 0 0 2px var(--line);
  }
  .floor :global(canvas) { margin-top: -40px; }
  .row { display: flex; gap: 8px; }
  .stage .note { text-align: center; font-size: 11.5px; }
  .controls { display: flex; flex-direction: column; gap: 16px; min-width: 0; }

  .presets { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 6px; }
  .preset { display: inline-flex; align-items: center; gap: 7px; padding: 6px 10px; font-size: 12.5px; font-weight: 600; border: 2px solid var(--line); background: var(--paper); }
  .preset:hover { border-color: var(--navy); }
  .preset.on { border-color: var(--navy); background: var(--gold-soft); }
  .dots { display: inline-flex; }
  .dots i { width: 9px; height: 9px; box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.25); }

  .colour { display: grid; grid-template-columns: 64px minmax(0, 1fr); align-items: center; gap: 10px; padding: 7px 0; border-top: 2px solid var(--cream); }
  .panel h2 + .colour { border-top: 0; }
  .colour b { font-size: 13px; }
  .swatches { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .sw, .pick span { width: 24px; height: 24px; padding: 0; border: 2px solid var(--navy); background: var(--c); box-shadow: inset 0 0 0 2px #fff; }
  .sw:hover { translate: 0 -1px; }
  .sw.on, .pick.on span { outline: 3px solid var(--gold); outline-offset: 1px; }
  .pick { position: relative; display: inline-grid; cursor: pointer; }
  .pick span { display: block; background: conic-gradient(from 0deg, #e0605a, #e3a832, #6cc070, #6aa8e8, #b9b4e8, #e0605a); }
  .pick.on span { background: var(--c); }
  .pick input { position: absolute; inset: 0; opacity: 0; width: 100%; height: 100%; min-width: 0; padding: 0; border: 0; cursor: pointer; }
  .pick:focus-within span { outline: 3px solid var(--navy); outline-offset: 1px; }

  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 8px; }
  .chip { display: inline-flex; gap: 6px; align-items: center; padding: 6px 12px; font-size: 12.5px; font-weight: 600; border: 2px solid var(--line); background: var(--paper); }
  .chip.on { border-color: var(--navy); background: var(--navy); color: var(--cream); }
  .chip:hover:not(.on) { border-color: var(--navy); }

  @container page (max-width: 600px) {
    .layout { grid-template-columns: minmax(0, 1fr); }
    .stage { position: static; }
  }
  @media (prefers-reduced-motion: reduce) {
    .sw:hover { translate: none; }
  }
</style>
