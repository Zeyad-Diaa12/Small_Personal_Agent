<script lang="ts">
  // "What's New" modal shown once after each upgrade and reopenable from Getting started or About.
  import { onMount } from "svelte";
  import Icon from "../../ui/Icon.svelte";
  import Sprite from "../character/Sprite.svelte";
  import type { Tab } from "../settings/format";
  import { LATEST_RELEASE, RELEASES } from "./releases";

  let {
    onclose,
    onnavigate,
  }: {
    onclose: () => void;
    onnavigate?: (tab: Tab) => void;
  } = $props();

  let showOlder = $state(false);
  let closeBtn: HTMLButtonElement | undefined = $state();
  const older = RELEASES.slice(1);

  onMount(() => {
    closeBtn?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onclose();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });

  function jump(tab: Tab) {
    onclose();
    onnavigate?.(tab);
  }
</script>

<div class="backdrop" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) onclose(); }}>
  <div class="modal" role="dialog" aria-modal="true" aria-labelledby="whatsnew-title">
    <header class="mhead">
      <div class="hero-sprite" aria-hidden="true">
        <Sprite anim="idle" reaction="wave" scale={1} />
      </div>
      <div class="htext">
        <div class="badges">
          <span class="ver"><Icon name="sparkle" size={10} /> What's new in v{LATEST_RELEASE.version}</span>
          <span class="date">{LATEST_RELEASE.date}</span>
        </div>
        <h2 id="whatsnew-title">{LATEST_RELEASE.headline}</h2>
      </div>
      <button type="button" class="close" aria-label="Close What's New" onclick={onclose} bind:this={closeBtn}>
        <Icon name="close" size={12} />
      </button>
    </header>

    <div class="mbody">
      <ul class="features">
        {#each LATEST_RELEASE.items as item}
          <li>
            <span class="ic" aria-hidden="true"><Icon name={item.icon} size={15} /></span>
            <div class="ftext">
              <b>{item.title}</b>
              <p>{item.summary}</p>
            </div>
            {#if item.tab && onnavigate}
              <button type="button" class="ghost try" onclick={() => jump(item.tab!)}>
                {item.action ?? "Open"}
              </button>
            {/if}
          </li>
        {/each}
      </ul>

      {#if older.length}
        <div class="older">
          <button type="button" class="older-toggle" aria-expanded={showOlder} onclick={() => (showOlder = !showOlder)}>
            <span>Earlier updates ({older.map((r) => `v${r.version}`).join(", ")})</span>
            <span class="chev" class:open={showOlder}><Icon name="chevron" size={11} /></span>
          </button>
          {#if showOlder}
            {#each older as rel}
              <div class="old-rel">
                <div class="old-head"><b>v{rel.version}</b><span>{rel.date}</span> · {rel.headline}</div>
                <ul>
                  {#each rel.items as item}
                    <li>
                      <Icon name={item.icon} size={12} />
                      <span><b>{item.title}:</b> {item.summary}</span>
                    </li>
                  {/each}
                </ul>
              </div>
            {/each}
          {/if}
        </div>
      {/if}
    </div>

    <footer class="mfoot">
      <span class="foot-note">You can revisit this anytime in <b>Getting started</b> or <b>About</b>.</span>
      <button type="button" class="primary" onclick={onclose}>Got it</button>
    </footer>
  </div>
</div>

<style>
  .backdrop {
    position: fixed; inset: 0; z-index: 80;
    display: grid; place-items: center; padding: 20px;
    background: rgba(18, 26, 44, 0.56);
    animation: fade 140ms ease-out both;
  }
  @keyframes fade { from { opacity: 0; } }
  .modal {
    width: min(640px, 100%); max-height: min(84vh, 720px);
    display: flex; flex-direction: column;
    background: var(--surface-raised); border: 2px solid var(--navy);
    box-shadow: 6px 6px 0 rgba(18, 26, 44, 0.34);
    animation: rise 160ms cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  @keyframes rise { from { opacity: 0; translate: 0 8px; } }

  .mhead {
    display: flex; align-items: center; gap: 14px;
    padding: 14px 16px; background: var(--navy); color: #fff;
    border-bottom: 2px solid var(--gold);
  }
  .hero-sprite {
    width: 54px; height: 54px; flex: none; overflow: hidden;
    display: flex; align-items: flex-end; justify-content: center;
    background: var(--paper); border: 2px solid var(--gold);
  }
  .htext { flex: 1; min-width: 0; }
  .badges { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
  .ver {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 7px; font-size: 11px; font-weight: 800; letter-spacing: 0.04em;
    text-transform: uppercase; background: var(--gold); color: var(--navy);
  }
  .date { font-size: 11.5px; color: #c5cbe0; font-variant-numeric: tabular-nums; }
  .mhead h2 { margin: 0; font-size: 16px; font-weight: 800; line-height: 1.3; color: #fff; }
  .close {
    width: 30px; height: 30px; min-height: 30px; padding: 0; flex: none;
    display: grid; place-items: center; background: var(--navy-2);
    border: 2px solid var(--navy-border); color: #d8deef; box-shadow: none;
  }
  .close:hover { background: var(--navy-3); color: #fff; border-color: var(--gold); box-shadow: none; }

  .mbody { flex: 1; min-height: 0; overflow-y: auto; padding: 16px 18px; display: flex; flex-direction: column; gap: 14px; background: var(--paper); }
  .features { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
  .features li {
    display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center;
    padding: 12px 14px; background: var(--surface-raised); border: 2px solid var(--line);
    box-shadow: 0 2px 0 rgba(31, 42, 68, 0.06);
  }
  .ic {
    width: 32px; height: 32px; display: grid; place-items: center; flex: none;
    background: var(--gold-soft); border: 2px solid var(--gold); color: var(--navy);
  }
  .ftext { min-width: 0; }
  .ftext b { display: block; font-size: 13.5px; color: var(--navy); }
  .ftext p { margin: 3px 0 0; font-size: 12.5px; color: var(--muted); line-height: 1.45; }
  .try { white-space: nowrap; font-size: 12px; padding: 5px 10px; }

  .older { border-top: 2px solid var(--cream); padding-top: 10px; }
  .older-toggle {
    width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 10px; background: transparent; border: 2px solid var(--line);
    color: var(--navy); font-size: 12px; font-weight: 700; box-shadow: none;
  }
  .older-toggle:hover { background: var(--surface-raised); border-color: var(--navy); box-shadow: none; }
  .chev { display: grid; place-items: center; transition: transform 140ms ease-out; }
  .chev.open { transform: rotate(180deg); }

  .old-rel {
    margin-top: 8px; padding: 10px 12px; background: var(--surface-raised); border: 2px solid var(--cream);
  }
  .old-head { font-size: 12px; color: var(--muted); margin-bottom: 6px; }
  .old-head b { color: var(--navy); margin-right: 6px; }
  .old-rel ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 5px; }
  .old-rel li { display: flex; align-items: flex-start; gap: 7px; font-size: 12px; color: var(--ink); line-height: 1.4; }
  .old-rel li :global(svg) { margin-top: 2px; color: var(--navy); }

  .mfoot {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 12px 16px; background: var(--surface-raised); border-top: 2px solid var(--line);
  }
  .foot-note { font-size: 12px; color: var(--muted); }
  .foot-note b { color: var(--navy); }

  @media (max-width: 560px) {
    .features li { grid-template-columns: auto minmax(0, 1fr); }
    .features li .try { grid-column: 2; justify-self: start; }
  }
</style>
