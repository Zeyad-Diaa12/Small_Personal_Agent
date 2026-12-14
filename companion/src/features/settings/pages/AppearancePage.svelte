<script lang="ts">
  // What the character looks like: hairstyle, face, outfit, colours and accessories, with a live
  // preview of the unsaved look. Only looks; the agent's states keep their own cues.
  import { onDestroy, untrack } from "svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { Anim, Reaction } from "../../../core/types";
  import { CLICK, pickNew } from "../../character/chatter";
  import {
    ACCESSORIES, BED_DECOR, BED_EFFECTS, BED_STYLES, BROWS, BROWS_HIDDEN, colorOf, COLORS, DEFAULT_LOOK, defaultColor, EYE_SHAPES,
    HAIRSTYLES, normalize, OUTFIT_STYLES, QUILT_PATTERNS, withAccessory, type Appearance, type Color,
  } from "../../character/appearance";
  import Sprite from "../../character/Sprite.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const look = $derived(s.companion.appearance as Appearance);

  const NAMES: Record<string, string> = {
    tousled: "Tousled", neat: "Neat", bob: "Bob", spiky: "Spiky", ponytail: "Ponytail", long: "Long", buzz: "Buzz", curly: "Curly",
    hoodie: "Hoodie", tshirt: "T-shirt", cardigan: "Cardigan", jacket: "Jacket",
    round: "Round", sleepy: "Sleepy", sparkle: "Sparkle", none: "None", soft: "Soft", bold: "Bold",
    hat: "Beanie", cap: "Baseball cap", crown: "Crown", halo: "Halo", bandana: "Bandana", bow: "Bow", headphones: "Headphones", glasses: "Glasses",
    sunglasses: "Sunglasses", earrings: "Earrings", scarf: "Scarf", cape: "Cape", backpack: "Backpack",
    cat_ears: "Cat ears", flower: "Flower clip", bowtie: "Bow tie", necklace: "Necklace", wings: "Wings",
    planks: "Planks", arch: "Arch", spindles: "Spindles", cozy: "Cushioned", castle: "Castle", canopy: "Canopy", cloud: "Cloud",
    lights: "Fairy lights", bunting: "Bunting", mobile: "Star mobile", teddy: "Teddy bear",
    fireflies: "Fireflies", snow: "Snow",
    diamonds: "Diamonds", stripes: "Stripes", checks: "Checks", dots: "Dots", stars: "Stars", plain: "Plain",
  };
  const name = (k: string) => NAMES[k] ?? k;

  const SWATCHES: Record<Color, string[]> = {
    skin: ["#f6cfa8", "#ffe0c4", "#e8b48a", "#c68b5e", "#9c6440", "#6b4329"],
    hair: ["#8b4a2b", "#2b2321", "#e8c070", "#b8452a", "#d8d4cc", "#6a4fa0", "#2f7f86", "#d8607a"],
    eyes: ["#2b1d1c", "#3d6fb4", "#3f8a4f", "#8a5a2b", "#6b5aa8", "#e3a832"],
    outfit: ["#f1e8d6", "#1f2a44", "#c8443c", "#3f7a4a", "#e3a832", "#6a5c80", "#2f6f7d"],
    trim: ["#3d3a4a", "#e3a832", "#f4ecd8", "#a63d2d", "#2f6f7d"],
    pants: ["#34313f", "#2c3e66", "#6b5a46", "#c9b48a", "#2f4a3a", "#1c1c22"],
    shoes: ["#f5f3ee", "#2b2b30", "#c8443c", "#e3a832", "#4a6aa8"],
  };
  const ACCENT = ["#4660a0", "#a63d2d", "#3f7a4a", "#e3a832", "#6a5c80", "#1f2a44", "#f4ecd8", "#d8607a"];
  const LABEL: Record<string, string> = { skin: "Skin", hair: "Hair", eyes: "Eyes", outfit: "Outfit", trim: "Trim", pants: "Pants", shoes: "Shoes" };
  // The bed's colours, with swatches that suit each part.
  const BED: [string, string, string[]][] = [
    ["bed_frame", "Frame", ["#9c663c", "#6e4428", "#d8b48a", "#3d3a4a", "#b8bcc8", "#f4ecd8", "#2f6f7d"]],
    ["quilt", "Quilt", ["#4e70aa", "#a63d2d", "#3f7a4a", "#6a5c80", "#e3a832", "#d8607a", "#f4ecd8"]],
    ["quilt_pattern", "Pattern", ["#e3a832", "#f4ecd8", "#d8607a", "#1f2a44", "#9fd8e0", "#3f7a4a"]],
    ["pillow", "Pillow", ["#fbf8f0", "#f4ecd8", "#d8e4f4", "#f8d8e0", "#e0f0d8", "#3d3a4a"]],
  ];

  type Tab = "body" | "hair" | "face" | "outfit" | "accessories" | "bed";
  const TABS: [Tab, string][] = [["body", "Body"], ["hair", "Hair"], ["face", "Face"], ["outfit", "Outfit"], ["accessories", "Accessories"], ["bed", "Bed"]];
  let tab = $state<Tab>("body");

  const PRESETS: [string, Partial<Appearance>][] = [
    ["Classic", {}],
    ["Night owl", { hairstyle: "neat", outfit_style: "jacket", hair: "#2b2321", eyes: "#e3a832", outfit: "#1f2a44", trim: "#e3a832", pants: "#1c1c22", shoes: "#2b2b30", brows: "soft", accessories: ["glasses"] }],
    ["Explorer", { hairstyle: "tousled", outfit_style: "jacket", hair: "#b8452a", outfit: "#3f7a4a", trim: "#e3a832", pants: "#6b5a46", shoes: "#2b2b30", freckles: true, accessories: ["hat", "backpack"], accessory_colors: { hat: "#a63d2d" } }],
    ["Hero", { hairstyle: "spiky", outfit_style: "tshirt", outfit: "#2c3e66", trim: "#e3a832", pants: "#1c1c22", shoes: "#c8443c", eye_shape: "sparkle", brows: "bold", accessories: ["cape"], accessory_colors: { cape: "#a63d2d" } }],
    ["Cozy", { hairstyle: "bob", outfit_style: "cardigan", hair: "#e8c070", eyes: "#3f8a4f", outfit: "#c8443c", trim: "#f4ecd8", pants: "#2c3e66", eye_shape: "sleepy", accessories: ["scarf"], accessory_colors: { scarf: "#f4ecd8" } }],
    ["Royal", { hairstyle: "long", outfit_style: "cardigan", hair: "#e8c070", outfit: "#6a5c80", trim: "#e3a832", pants: "#1f2a44", eye_shape: "sparkle", accessories: ["crown", "earrings", "cape"], accessory_colors: { cape: "#6a5c80" } }],
    ["DJ", { hairstyle: "ponytail", outfit_style: "tshirt", hair: "#d8607a", outfit: "#1f2a44", trim: "#d8607a", pants: "#34313f", shoes: "#2b2b30", accessories: ["headphones"], accessory_colors: { headphones: "#d8607a" } }],
    ["Gardener", { hairstyle: "curly", outfit_style: "hoodie", skin: "#9c6440", hair: "#2b2321", outfit: "#3f7a4a", pants: "#6b5a46", beard: true, brows: "bold", accessories: ["bandana"], accessory_colors: { bandana: "#e3a832" } }],
    ["Cool", { hairstyle: "spiky", outfit_style: "jacket", hair: "#2b2321", outfit: "#1f2a44", trim: "#e3a832", pants: "#1c1c22", shoes: "#f5f3ee", accessories: ["cap", "sunglasses"], accessory_colors: { cap: "#3872ba" } }],
    ["Angel", { hairstyle: "long", outfit_style: "cardigan", hair: "#e8c070", eyes: "#3d6fb4", outfit: "#f1e8d6", trim: "#e3a832", pants: "#f1e8d6", eye_shape: "sparkle", accessories: ["halo", "wings"] }],
  ];
  const full = (p: Partial<Appearance>) => normalize({ ...DEFAULT_LOOK, ...p });
  const PRESET_LOOKS = PRESETS.map(([n, p]) => [n, full(p)] as const);
  const key = (a: Appearance) => JSON.stringify(normalize(a));
  const current = $derived(key($state.snapshot(look)));

  // The preview shows the draft, a moment after the last change (composing a look takes a frame).
  let preview = $state<Appearance>(untrack(() => normalize($state.snapshot(store.s.companion.appearance))));
  let timer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    const draft = normalize($state.snapshot(look));
    clearTimeout(timer);
    timer = setTimeout(() => (preview = draft), 120);
  });

  const SHOW: [Anim, string][] = [["idle", "Idle"], ["walk", "Walk"], ["thinking", "Think"], ["success", "Done"], ["bed", "Sleep"]];
  const TRY_REACTIONS: [Reaction, string][] = [
    ["wave", "Wave"],
    ["dance", "Dance"],
    ["proud", "Proud"],
    ["shy", "Shy"],
    ["cheer", "Cheer"],
    ["zoom", "Zoom"],
  ];
  let shown = $state(0);
  let cycling = $state(true);
  let previewReaction = $state<Reaction | null>(null);
  let reactionBump = $state(0);
  const cycle = setInterval(() => { if (cycling && !previewReaction) shown = (shown + 1) % SHOW.length; }, 2600);
  onDestroy(() => { clearInterval(cycle); clearTimeout(timer); });

  function playReaction(r: Reaction) {
    cycling = false;
    previewReaction = r;
    reactionBump += 1;
  }

  const ACCESSORY_GROUPS: { title: string; hint?: string; items: string[] }[] = [
    { title: "Headwear", hint: "Pick one", items: ["hat", "cap", "crown", "bandana", "cat_ears"] },
    { title: "Hair & Aura", items: ["halo", "bow", "flower", "headphones"] },
    { title: "Face & Ears", hint: "Glasses or sunglasses", items: ["glasses", "sunglasses", "earrings"] },
    { title: "Neck", hint: "Pick one", items: ["scarf", "bowtie", "necklace"] },
    { title: "Back & Wings", items: ["cape", "backpack", "wings"] },
  ];

  const BACKDROPS: [string, string][] = [["room", "Room"], ["night", "Night"], ["park", "Park"], ["desktop", "Desktop"]];
  let backdrop = $state("room");

  // Undo: every change goes through `change`, which keeps the look before it. Quick changes in a
  // row (dragging a colour picker) count as one step.
  let history = $state<Appearance[]>([]);
  let lastChange = 0;
  function change(next: Appearance): void {
    const now = Date.now();
    if (now - lastChange > 600 || !history.length) history = [...history.slice(-39), normalize($state.snapshot(look))];
    lastChange = now;
    s.companion.appearance = normalize(next);
  }
  const edit = (patch: Partial<Appearance>) => change({ ...normalize($state.snapshot(look)), ...patch });
  function undo(): void {
    const prev = history.at(-1);
    if (!prev) return;
    history = history.slice(0, -1);
    lastChange = 0;
    s.companion.appearance = prev;
  }

  function wear(item: string, on: boolean): void {
    change(withAccessory(normalize($state.snapshot(look)), item, on));
  }
  function setAccessoryColor(item: string, c: string): void {
    edit({ accessory_colors: { ...look.accessory_colors, [item]: c } });
  }
  function setBedColor(slot: string, c: string): void {
    edit({ bed_colors: { ...(look.bed_colors ?? {}), [slot]: c } });
  }
  // Choosing the bed shows the sleep scene in the preview.
  function showBed(): void {
    cycling = false;
    shown = SHOW.findIndex(([a]) => a === "bed");
  }

  // Randomize, keeping what the user locked.
  let keepColours = $state(false);
  let keepShape = $state(false);
  const pick = <T,>(xs: readonly T[]): T => xs[Math.floor(Math.random() * xs.length)];
  const chance = (p: number) => Math.random() < p;
  function randomize(): void {
    let next = normalize($state.snapshot(look));
    if (!keepShape) {
      next = {
        ...next, hairstyle: pick(HAIRSTYLES), outfit_style: pick(OUTFIT_STYLES), eye_shape: pick(EYE_SHAPES),
        brows: pick(BROWS), blush: chance(0.7), freckles: chance(0.25), beard: chance(0.15), accessories: [],
      };
      for (let i = 0, n = Math.floor(Math.random() * 3); i < n; i++) next = withAccessory(next, pick(ACCESSORIES), true);
    }
    if (!keepColours) {
      for (const c of COLORS) next[c] = pick(SWATCHES[c]);
      next.beard_color = "";
      next.accessory_colors = Object.fromEntries(ACCESSORIES.map((a) => [a, pick(ACCENT)]));
      next.bed_colors = Object.fromEntries(BED.map(([slot, , sw]) => [slot, pick(sw)]));
    }
    if (!keepShape) {
      next = {
        ...next, bed_style: pick(BED_STYLES), quilt_pattern: pick(QUILT_PATTERNS), bed_effect: pick(BED_EFFECTS),
        bed_decor: BED_DECOR.filter(() => chance(0.4)),
      };
    }
    change(next);
  }

  const hiddenBrows = $derived(look.brows !== "none" && (BROWS_HIDDEN[look.brows] ?? []).includes(look.hairstyle));
  const worn = $derived(ACCESSORIES.filter((a) => look.accessories.includes(a)));
  let colourFor = $state<string | null>(null);
  const colourItem = $derived(colourFor && worn.includes(colourFor) ? colourFor : worn[0] ?? null);

  function onTabKey(e: KeyboardEvent, i: number): void {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = TABS[(i + step + TABS.length) % TABS.length][0];
    tab = next;
    document.getElementById(`tab-${next}`)?.focus();
  }
</script>

{#snippet swatchRow(label: string, value: string, swatches: string[], set: (c: string) => void, extra?: { label: string; on: boolean; pick: () => void })}
  <div class="colour">
    <b>{label}</b>
    <div class="swatches" role="radiogroup" aria-label="{label} colour">
      {#if extra}
        <button class="sw same" role="radio" aria-checked={extra.on} class:on={extra.on} title={extra.label} aria-label={extra.label} onclick={extra.pick}><span>=</span></button>
      {/if}
      {#each swatches as c}
        {@const on = !extra?.on && value === c}
        <button class="sw" role="radio" aria-checked={on} aria-label="{label} {c}" title={c} class:on style="--c:{c}" onclick={() => set(c)}>
          {#if on}<span class="sw-dot" aria-hidden="true"></span>{/if}
        </button>
      {/each}
      <label class="pick" title="Any colour" class:on={!extra?.on && !swatches.includes(value)}>
        <input type="color" {value} oninput={(e) => set(e.currentTarget.value)} aria-label="Custom {label.toLowerCase()} colour" />
        <span style="--c:{value}"></span>
      </label>
    </div>
  </div>
{/snippet}

{#snippet choice(label: string, options: readonly string[], value: string, set: (v: string) => void)}
  <div class="choice">
    <b>{label}</b>
    <div class="seg" role="radiogroup" aria-label={label}>
      {#each options as o}
        <button role="radio" aria-checked={value === o} class:on={value === o} onclick={() => set(o)}>{name(o)}</button>
      {/each}
    </div>
  </div>
{/snippet}

<div class="layout">
  <section class="panel stage" aria-label="Preview">
    <button type="button" class="floor {backdrop}" title="Click to poke SPA and test a reaction!" aria-label="Preview stage — click to test a reaction" onclick={() => playReaction(pickNew("studio-poke", CLICK))}>
      <span class="state-pill" aria-hidden="true">{previewReaction ? previewReaction : SHOW[shown][1]}</span>
      {#key reactionBump}
        <Sprite anim={SHOW[shown][0]} reaction={previewReaction} scale={4} frame="portrait" look={preview} onreactionend={() => (previewReaction = null)} />
      {/key}
      <span class="poke-tip" aria-hidden="true">Click to poke</span>
    </button>
    <div class="stage-bar">
      <div class="seg small" role="radiogroup" aria-label="Preview animation">
        {#each SHOW as [, label], i}
          <button type="button" role="radio" aria-checked={!previewReaction && shown === i} class:on={!previewReaction && shown === i} onclick={() => { previewReaction = null; shown = i; cycling = false; }}>{label}</button>
        {/each}
      </div>
    </div>
    <div class="try-reacts" role="group" aria-label="Try reactions">
      <span class="try-lbl">Try:</span>
      {#each TRY_REACTIONS as [r, label]}
        <button type="button" class="rchip" class:on={previewReaction === r} onclick={() => playReaction(r)}>{label}</button>
      {/each}
    </div>
    <div class="stage-row">
      <div class="backdrops" role="radiogroup" aria-label="Preview background (this preview only)">
        {#each BACKDROPS as [id, label]}
          <button class="bd {id}" role="radio" aria-checked={backdrop === id} class:on={backdrop === id} title="{label} background, for this preview only" aria-label="{label} background" onclick={() => (backdrop = id)}></button>
        {/each}
      </div>
      <button class="icon-btn" class:on={cycling} aria-pressed={cycling} title={cycling ? "Stop cycling animations" : "Cycle animations"} aria-label="Cycle animations" onclick={() => (cycling = !cycling)}>
        <Icon name={cycling ? "pause" : "play"} size={12} />
      </button>
    </div>
    <div class="actions">
      <button class="primary" onclick={randomize}><Icon name="refresh" size={12} /> Randomize</button>
      <button class="ghost" onclick={undo} disabled={!history.length} title="Undo the last change">Undo</button>
      <button class="ghost" onclick={() => change(full({}))} disabled={current === key(full({}))}>Reset</button>
    </div>
    <div class="locks" role="group" aria-label="Keep when randomizing">
      <label class="lock"><input type="checkbox" bind:checked={keepShape} /> Keep shape</label>
      <label class="lock"><input type="checkbox" bind:checked={keepColours} /> Keep colours</label>
    </div>
    <p class="note">The look never changes what SPA does. Its states keep their own signs, such as the wrench or the thought bubble.</p>
  </section>

  <div class="controls">
    <section class="panel">
      <h2><Icon name="face" size={14} /> Looks</h2>
      <div class="presets">
        {#each PRESET_LOOKS as [label, p]}
          {@const on = current === key(p)}
          <button class="preset" class:on aria-pressed={on} onclick={() => change(p)}>
            <span class="mini" aria-hidden="true"><Sprite anim="idle" scale={2} frame="portrait" look={p} /></span>
            <span class="pname">{label}</span>
          </button>
        {/each}
      </div>
    </section>

    <section class="panel editor">
      <div class="tabs" role="tablist" aria-label="Parts of the look">
        {#each TABS as [id, label], i}
          {@const badge = id === "accessories" && worn.length ? worn.length : id === "bed" && look.bed_decor.length ? look.bed_decor.length : 0}
          <button id="tab-{id}" role="tab" aria-selected={tab === id} aria-controls="pane-{id}" tabindex={tab === id ? 0 : -1} class:on={tab === id}
            onclick={() => { tab = id; if (id === "bed") showBed(); }} onkeydown={(e) => onTabKey(e, i)}>
            {label}{#if badge}<span class="tbadge">{badge}</span>{/if}
          </button>
        {/each}
      </div>

      <div class="pane" id="pane-{tab}" role="tabpanel" aria-labelledby="tab-{tab}">
        {#if tab === "body"}
          {@render swatchRow("Skin", look.skin, SWATCHES.skin, (c) => edit({ skin: c }))}
          {@render swatchRow("Eyes", look.eyes, SWATCHES.eyes, (c) => edit({ eyes: c }))}
        {:else if tab === "hair"}
          <div class="choice">
            <b>Style</b>
            <div class="tiles" role="radiogroup" aria-label="Hairstyle">
              {#each HAIRSTYLES as h}
                <button class="tile" role="radio" aria-checked={look.hairstyle === h} class:on={look.hairstyle === h} onclick={() => edit({ hairstyle: h })}>{name(h)}</button>
              {/each}
            </div>
          </div>
          {@render swatchRow("Colour", look.hair, SWATCHES.hair, (c) => edit({ hair: c }))}
        {:else if tab === "face"}
          {@render choice("Eyes", EYE_SHAPES, look.eye_shape, (v) => edit({ eye_shape: v }))}
          {@render choice("Brows", BROWS, look.brows, (v) => edit({ brows: v }))}
          {#if hiddenBrows}<p class="note hint">The {name(look.hairstyle).toLowerCase()} fringe covers the brows.</p>{/if}
          <div class="toggles">
            <div class="toggle"><b>Blush</b><Switch on={look.blush} set={(v) => edit({ blush: v })} label="Blush" /></div>
            <div class="toggle"><b>Freckles</b><Switch on={look.freckles} set={(v) => edit({ freckles: v })} label="Freckles" /></div>
            <div class="toggle"><b>Beard</b><Switch on={look.beard} set={(v) => edit({ beard: v })} label="Beard" /></div>
          </div>
          {#if look.beard}
            {@render swatchRow("Beard", colorOf(look, "beard"), SWATCHES.hair, (c) => edit({ beard_color: c }),
              { label: "Same as the hair", on: !look.beard_color, pick: () => edit({ beard_color: "" }) })}
          {/if}
          <p class="note">Eye shapes change the open eyes. Blinking, sleeping and other expressions stay the same, so you can always tell what SPA is doing.</p>
        {:else if tab === "outfit"}
          {@render choice("Style", OUTFIT_STYLES, look.outfit_style, (v) => edit({ outfit_style: v }))}
          {#each ["outfit", "trim", "pants", "shoes"] as const as c}
            {@render swatchRow(LABEL[c], look[c], SWATCHES[c], (v) => edit({ [c]: v }))}
          {/each}
        {:else if tab === "bed"}
          <div class="choice">
            <b>Headboard</b>
            <div class="tiles" role="radiogroup" aria-label="Headboard">
              {#each BED_STYLES as b}
                <button class="tile" role="radio" aria-checked={look.bed_style === b} class:on={look.bed_style === b} onclick={() => { edit({ bed_style: b }); showBed(); }}>{name(b)}</button>
              {/each}
            </div>
          </div>
          <div class="choice">
            <b>Quilt</b>
            <div class="tiles" role="radiogroup" aria-label="Quilt">
              {#each QUILT_PATTERNS as q}
                <button class="tile quilt" role="radio" aria-checked={look.quilt_pattern === q} class:on={look.quilt_pattern === q}
                  onclick={() => { edit({ quilt_pattern: q }); showBed(); }}>
                  <i class="qp {q}" style="--q:{colorOf(look, 'quilt')}; --p:{colorOf(look, 'quilt_pattern')}" aria-hidden="true"></i>{name(q)}
                </button>
              {/each}
            </div>
          </div>
          <div class="choice">
            <b>Extras</b>
            <div class="items" role="group" aria-label="Bed decorations">
              {#each BED_DECOR as d}
                {@const on = look.bed_decor.includes(d)}
                <button class="item" class:on aria-pressed={on} onclick={() => { edit({ bed_decor: on ? look.bed_decor.filter((x) => x !== d) : [...look.bed_decor, d] }); showBed(); }}>
                  <span>{name(d)}</span>
                  {#if on}<Icon name="check" size={11} />{/if}
                </button>
              {/each}
            </div>
          </div>
          <div class="choice">
            <b>Around it</b>
            <div class="seg" role="radiogroup" aria-label="Around the bed">
              {#each BED_EFFECTS as e}
                <button role="radio" aria-checked={look.bed_effect === e} class:on={look.bed_effect === e} onclick={() => { edit({ bed_effect: e }); showBed(); }}>{name(e)}</button>
              {/each}
            </div>
          </div>
          {#each BED as [slot, label, sw]}
            {#if slot !== "quilt_pattern" || look.quilt_pattern !== "plain"}
              {@render swatchRow(label, colorOf(look, slot), [defaultColor(slot), ...sw.filter((c) => c !== defaultColor(slot))], (c) => { setBedColor(slot, c); showBed(); })}
            {/if}
          {/each}
          <p class="note">The bed only shows while SPA sleeps, after the time you set on the Companion page.</p>
        {:else}
          <div class="acc-head">
            <span class="acc-count">{worn.length ? `${worn.length} equipped` : "None equipped"}</span>
            {#if worn.length}
              <button type="button" class="ghost clear-acc" onclick={() => edit({ accessories: [] })}>Clear all</button>
            {/if}
          </div>
          {#each ACCESSORY_GROUPS as grp}
            <div class="acc-group">
              <div class="acc-ghead"><b>{grp.title}</b>{#if grp.hint}<small>{grp.hint}</small>{/if}</div>
              <div class="items" role="group" aria-label={grp.title}>
                {#each grp.items as acc}
                  {@const on = look.accessories.includes(acc)}
                  <button type="button" class="item" class:on aria-pressed={on} onclick={() => wear(acc, !on)}>
                    <i class="dot" style="--c:{colorOf(look, acc)}" aria-hidden="true"></i>
                    <span>{name(acc)}</span>
                    {#if on}<Icon name="check" size={11} />{/if}
                  </button>
                {/each}
              </div>
            </div>
          {/each}
          {#if colourItem}
            <div class="item-colour">
              {#if worn.length > 1}
                <div class="seg small" role="radiogroup" aria-label="Accessory to colour">
                  {#each worn as w}
                    <button role="radio" aria-checked={colourItem === w} class:on={colourItem === w} onclick={() => (colourFor = w)}>{name(w)}</button>
                  {/each}
                </div>
              {/if}
              {@render swatchRow(name(colourItem), colorOf(look, colourItem), [defaultColor(colourItem), ...ACCENT.filter((c) => c !== defaultColor(colourItem))], (c) => setAccessoryColor(colourItem, c))}
            </div>
          {:else}
            <p class="note">Put something on to choose its colour.</p>
          {/if}
        {/if}
      </div>
    </section>
  </div>
</div>

<style>
  .layout { display: grid; grid-template-columns: 252px minmax(0, 1fr); gap: 16px; align-items: start; }
  .stage { position: sticky; top: 0; display: flex; flex-direction: column; align-items: stretch; gap: 10px; }

  /* The stage: a pixel floor under the character, with a few backgrounds to try the look on. */
  .floor {
    position: relative;
    --wall: var(--paper); --ground: var(--cream); --edge: var(--line);
    width: 100%; display: grid; place-items: center; padding: 30px 0 18px; overflow: hidden;
    background:
      repeating-linear-gradient(90deg, transparent 0 22px, rgba(0, 0, 0, 0.045) 22px 24px) bottom / 100% 22% no-repeat,
      linear-gradient(to bottom, var(--wall) 0 78%, var(--edge) 78% 79.5%, var(--ground) 79.5% 100%);
    border: 2px solid var(--navy); box-shadow: none; cursor: pointer;
  }
  .floor:hover:not(:disabled) { border-color: var(--navy); box-shadow: none; }
  .floor:active:not(:disabled) { transform: none; }
  .poke-tip {
    position: absolute; left: 7px; top: 7px; z-index: 2; padding: 2px 6px;
    font-size: 10px; font-weight: 700; color: var(--navy); background: rgba(255, 255, 255, 0.88);
    border: 1px solid var(--line); opacity: 0; transition: opacity 140ms ease-out; pointer-events: none;
  }
  .floor:hover .poke-tip, .floor:focus-visible .poke-tip { opacity: 1; }
  .try-reacts { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
  .try-lbl { font-size: 11px; font-weight: 700; color: var(--muted); margin-right: 2px; }
  .rchip {
    min-height: 24px; padding: 2px 7px; font-size: 11px; font-weight: 700;
    background: var(--surface); border: 2px solid var(--line); color: var(--navy); box-shadow: none;
  }
  .rchip:hover:not(:disabled) { border-color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .rchip.on, .rchip.on:hover:not(:disabled) { background: var(--navy); border-color: var(--navy); color: var(--gold-soft); }
  .acc-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .acc-count { font-size: 12px; font-weight: 700; color: var(--muted); }
  .clear-acc { min-height: 26px; padding: 3px 9px; font-size: 11.5px; }
  .acc-group { display: flex; flex-direction: column; gap: 6px; }
  .acc-ghead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .acc-ghead b { font-size: 12.5px; color: var(--navy); }
  .acc-ghead small { font-size: 11px; color: var(--muted); }
  .state-pill {
    position: absolute; top: 7px; right: 7px; z-index: 2;
    padding: 2px 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase;
    background: rgba(31, 42, 68, 0.86); color: var(--gold-soft); border: 1px solid rgba(244, 236, 216, 0.25);
    pointer-events: none;
  }
  .floor.night {
    --wall: #1f2a44; --ground: #2c3654; --edge: #e3a832;
    background:
      radial-gradient(circle, #f4ecd8 0 1px, transparent 1.5px) 0 0 / 34px 30px,
      radial-gradient(circle, #e3a832 0 1px, transparent 1.5px) 17px 15px / 34px 30px,
      linear-gradient(to bottom, var(--wall) 0 78%, var(--edge) 78% 79.5%, var(--ground) 79.5% 100%);
  }
  .floor.park {
    background:
      repeating-linear-gradient(90deg, #5d9a52 0 3px, #6cad5f 3px 7px) bottom / 100% 21% no-repeat,
      linear-gradient(to bottom, #a9d4ec 0 55%, #c8e5f2 55% 79%, #4f8746 79% 80%, #6cad5f 80% 100%);
  }
  .floor.desktop {
    background: repeating-conic-gradient(#e9e6df 0 25%, #fff 0 50%) 0 0 / 16px 16px;
  }
  .floor :global(canvas) { display: block; }
  .stage-bar { display: flex; }
  .stage-bar .seg { flex: 1; min-width: 0; flex-wrap: nowrap; }
  .stage-bar .seg button { flex: 1; min-width: 0; padding: 5px 2px; font-size: 11px; }
  .stage-bar .seg button:last-child { border-right: 0; }
  .stage-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .icon-btn { display: grid; place-items: center; width: 32px; height: 28px; min-height: 28px !important; padding: 0; border: 2px solid var(--navy); background: var(--surface-raised); box-shadow: none; }
  .icon-btn.on { background: var(--gold-soft); }
  .icon-btn:hover:not(:disabled) { background: var(--gold-soft); box-shadow: none; }
  .backdrops { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
  .bd { width: 28px; height: 22px; min-height: 22px !important; padding: 0; border: 2px solid var(--navy); box-shadow: none; }
  .bd.room { background: linear-gradient(to bottom, var(--paper) 0 60%, var(--cream) 60%); }
  .bd.night { background: linear-gradient(to bottom, #1f2a44 0 60%, #2c3654 60%); }
  .bd.park { background: linear-gradient(to bottom, #a9d4ec 0 60%, #6cad5f 60%); }
  .bd.desktop { background: repeating-conic-gradient(#e9e6df 0 25%, #fff 0 50%) 0 0 / 8px 8px; }
  .bd:hover:not(.on) { translate: 0 -1px; }
  .bd.on { outline: 2px solid var(--gold); outline-offset: 2px; }
  .actions { display: flex; gap: 6px; }
  .actions button { min-width: 0; padding-left: 8px; padding-right: 8px; }
  .actions .primary { flex: 1; justify-content: center; }
  .locks { display: flex; gap: 14px; flex-wrap: wrap; padding-top: 2px; }
  .lock { flex-direction: row !important; align-items: center; gap: 7px !important; font-size: 12px !important; font-weight: 600; cursor: pointer; }
  .stage .note { text-align: center; font-size: 11.5px; }
  .controls { display: flex; flex-direction: column; gap: 14px; min-width: 0; }

  /* Presets as cards with the look itself on them. */
  .presets { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 7px; margin-top: 8px; }
  @container page (max-width: 720px) { .presets { grid-template-columns: repeat(auto-fill, minmax(78px, 1fr)); } }
  .preset {
    display: flex; flex-direction: column; align-items: center; gap: 3px; padding: 3px 3px 7px;
    border: 2px solid var(--line); background: var(--surface-raised); box-shadow: none;
    min-width: 0; overflow: hidden;
  }
  .preset:hover:not(.on) { border-color: var(--navy); background: var(--paper); box-shadow: 2px 2px 0 var(--cream); }
  .preset.on { border-color: var(--navy); background: var(--gold-soft); box-shadow: 2px 2px 0 var(--navy); }
  .preset:active:not(:disabled) { transform: none; }
  .mini { display: flex; align-items: flex-start; justify-content: center; width: 100%; height: 54px; overflow: hidden; }
  .mini :global(canvas) { flex: none; margin-top: 2px; }
  .pname { font-size: 11.5px; font-weight: 700; color: var(--navy); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }

  /* The editor: tabs over the parts of the look. */
  .editor { padding-top: 0; }
  .tabs { display: flex; gap: 2px; margin: 0 -18px; padding: 6px 12px 0; background: var(--paper); border-bottom: 2px solid var(--line); overflow-x: auto; scrollbar-width: none; }
  .tabs button {
    position: relative; padding: 8px 11px 10px; border: 0; background: transparent; box-shadow: none;
    font-size: 12.5px; font-weight: 700; color: var(--muted); white-space: nowrap;
  }
  .tabs button:hover:not(.on) { color: var(--navy); background: rgba(244, 236, 216, 0.65); box-shadow: none; }
  .tabs button:active:not(:disabled) { transform: none; }
  .tabs button.on { color: var(--navy); background: var(--surface); }
  .tabs button.on::after { content: ""; position: absolute; left: 0; right: 0; bottom: -2px; height: 4px; background: var(--gold); }
  .tabs button:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .tbadge {
    display: inline-grid; place-items: center; min-width: 16px; height: 16px; padding: 0 4px;
    font-size: 10px; font-weight: 800; background: var(--navy); color: var(--gold-soft);
    font-variant-numeric: tabular-nums;
  }
  .pane { padding-top: 8px; }

  .choice { display: grid; grid-template-columns: 82px minmax(0, 1fr); align-items: center; gap: 10px; padding: 10px 0; border-top: 2px solid var(--cream); }
  .pane > :first-child { border-top: 0; }
  .choice b, .colour b, .toggle b { font-size: 13px; color: var(--navy); }
  .choice .seg { justify-self: start; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(86px, 1fr)); gap: 6px; }
  .tile { padding: 7px 8px; min-height: 36px; font-size: 12.5px; font-weight: 650; border: 2px solid var(--line); background: var(--surface-raised); box-shadow: none; }
  .tile:hover:not(.on) { border-color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .tile.on { border-color: var(--navy); background: var(--navy); color: var(--cream); box-shadow: none; }
  .tile:active:not(:disabled) { transform: none; }
  /* a little square of each quilt pattern, in the quilt's own colours */
  .tile.quilt { display: flex; align-items: center; justify-content: flex-start; gap: 7px; text-align: left; }
  .qp { flex: none; width: 14px; height: 14px; border: 2px solid var(--navy); background-color: var(--q); image-rendering: pixelated; }
  .tile.on .qp { border-color: var(--cream); }
  .qp.diamonds { background-image: linear-gradient(45deg, transparent 42%, var(--p) 42% 58%, transparent 58%), linear-gradient(-45deg, transparent 42%, var(--p) 42% 58%, transparent 58%); background-size: 7px 7px; }
  .qp.stripes { background-image: linear-gradient(90deg, transparent 40%, var(--p) 40% 70%, transparent 70%); background-size: 5px 100%; }
  .qp.checks { background-image: linear-gradient(90deg, var(--p) 2px, transparent 2px), linear-gradient(var(--p) 2px, transparent 2px); background-size: 6px 6px; }
  .qp.dots { background-image: radial-gradient(var(--p) 1.2px, transparent 1.6px); background-size: 5px 5px; }
  .qp.stars { background-image: radial-gradient(var(--p) 1.8px, transparent 2.2px); background-size: 8px 8px; background-position: 1px 1px; }
  .hint { margin: -4px 0 4px 82px; font-size: 12px; }

  .toggles { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 8px; padding: 10px 0; border-top: 2px solid var(--cream); }
  .toggle { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 11px; background: var(--surface-raised); border: 2px solid var(--line); }

  .colour { display: grid; grid-template-columns: 82px minmax(0, 1fr); align-items: center; gap: 10px; padding: 10px 0; border-top: 2px solid var(--cream); }
  .colour b { overflow-wrap: anywhere; }
  .swatches { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
  .sw, .pick span {
    position: relative; width: 26px; height: 26px; min-height: 26px !important; padding: 0;
    border: 2px solid var(--navy); background: var(--c); box-shadow: inset 0 0 0 2px #fff;
  }
  .sw:hover { translate: 0 -1px; box-shadow: inset 0 0 0 2px #fff; }
  .sw:active:not(:disabled) { transform: none; }
  .sw.on, .pick.on span { outline: 3px solid var(--gold); outline-offset: 1px; }
  .sw-dot {
    width: 6px; height: 6px; background: #fff; border: 1px solid var(--navy);
    box-shadow: 0 0 0 1px rgba(18, 26, 44, 0.35);
  }
  .sw.same { display: grid; place-items: center; background: var(--surface-raised); font-weight: 800; font-size: 13px; color: var(--navy); }
  .pick { position: relative; display: inline-grid; cursor: pointer; }
  .pick span { display: block; background: conic-gradient(from 0deg, #e0605a, #e3a832, #6cc070, #6aa8e8, #b9b4e8, #e0605a); }
  .pick.on span { background: var(--c); }
  .pick input { position: absolute; inset: 0; opacity: 0; width: 100%; height: 100%; min-width: 0; padding: 0; border: 0; cursor: pointer; }
  .pick:focus-within span { outline: 3px solid var(--navy); outline-offset: 1px; }

  .items { display: grid; grid-template-columns: repeat(auto-fill, minmax(122px, 1fr)); gap: 6px; margin-top: 4px; }
  .item {
    display: flex; align-items: center; justify-content: flex-start; gap: 8px;
    padding: 8px 10px; min-height: 36px; font-size: 12.5px; font-weight: 650;
    border: 2px solid var(--line); background: var(--surface-raised); box-shadow: none; text-align: left; min-width: 0;
  }
  .item span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .item:hover:not(.on) { border-color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .item:active:not(:disabled) { transform: none; }
  .item.on { border-color: var(--navy); background: var(--navy); color: var(--cream); box-shadow: none; }
  .dot { flex: none; width: 12px; height: 12px; background: var(--c); box-shadow: 0 0 0 2px currentColor; }
  .item-colour { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; padding-top: 10px; border-top: 2px solid var(--cream); }
  .item-colour .colour { border-top: 0; padding-top: 2px; }
  .item-colour .seg { align-self: flex-start; }

  @container page (max-width: 600px) {
    .layout { grid-template-columns: minmax(0, 1fr); }
    .stage { position: static; }
  }
  @media (prefers-reduced-motion: reduce) {
    .sw:hover { translate: none; }
  }
</style>
