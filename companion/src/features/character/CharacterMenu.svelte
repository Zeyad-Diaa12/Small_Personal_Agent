<script lang="ts">
  // The right-click menu on the character, rendered in its own panel beside the character
  // (never inside the clipped sprite stage). Icons are drawn at 22px (2x their 11px grid)
  // in one centered column. Status and model lines reflect the core's real state (ADR-0021).
  import { onMount } from "svelte";
  import { shortcutLabel } from "../../platform/shortcuts.svelte";
  import Icon from "../../ui/Icon.svelte";

  let {
    chatOpen,
    canSleep,
    status,
    tone,
    busy,
    modelLabel = null,
    isCloud = false,
    standby = false,
    watchesActive = null,
    onToggleWatches = null,
    onchat,
    onsleep,
    onstop,
    onsettings,
    onquit,
    onclose,
    onheight,
  }: {
    chatOpen: boolean;
    canSleep: boolean;
    status: string;
    tone: "ok" | "work" | "ask" | "notice" | "error" | "off";
    busy: boolean;
    modelLabel?: string | null;
    isCloud?: boolean;
    standby?: boolean;
    watchesActive?: boolean | null;
    onToggleWatches?: (() => void) | null;
    onchat: () => void;
    onsleep: () => void;
    onstop: () => void;
    onsettings: () => void;
    onquit: () => void;
    onclose?: () => void;
    onheight?: (height: number) => void;
  } = $props();

  let menuEl: HTMLDivElement | undefined = $state();

  const modelSummary = $derived(
    isCloud
      ? `Cloud · ${modelLabel || "Cloud model"}`
      : standby
        ? "Standby (RAM freed)"
        : modelLabel
          ? `Local · ${modelLabel}`
          : null,
  );

  function menuItems(): HTMLButtonElement[] {
    if (!menuEl) return [];
    return Array.from(menuEl.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]:not(:disabled)'));
  }

  function onKeyDown(e: KeyboardEvent): void {
    const items = menuItems();
    if (!items.length) return;
    const idx = items.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      items[(idx + 1 + items.length) % items.length]?.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      items[(idx <= 0 ? items.length - 1 : idx - 1)]?.focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      items[0]?.focus();
    } else if (e.key === "End") {
      e.preventDefault();
      items[items.length - 1]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onclose?.();
    } else if (e.key === "Tab") {
      onclose?.();
    }
  }

  onMount(() => {
    const items = menuItems();
    items[0]?.focus({ preventScroll: true });
    const el = menuEl;
    if (!el || !onheight) return;
    const report = () => {
      // Measure full natural content height (scrollHeight + borders) so the window reserves
      // enough vertical space without clipping the last row or bottom border.
      const natural = Math.ceil(el.scrollHeight + 4);
      onheight(natural);
    };
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  });
</script>

<div
  bind:this={menuEl}
  class="menu"
  role="menu"
  aria-label="SPA menu"
  tabindex="-1"
  onkeydown={onKeyDown}
  oncontextmenu={(e) => e.preventDefault()}
>
  <header class="mhead" role="presentation">
    <p class="state" title={`SPA · ${status}`}>
      <span class="led {tone}" aria-hidden="true"></span>
      <b>SPA</b>
      <span class="what">{status}</span>
    </p>
    {#if modelSummary}
      <p
        class="model-line"
        class:cloud={isCloud}
        class:standby={standby && !isCloud}
        title={modelSummary}
      >
        <span
          class="led"
          class:cloud={isCloud}
          class:standby={standby && !isCloud}
          class:local={!isCloud && !standby}
          aria-hidden="true"
        ></span>
        <span class="what">{modelSummary}</span>
      </p>
    {/if}
  </header>

  <div class="items" role="presentation">
    <button type="button" role="menuitem" onclick={onchat}>
      <span class="ic" aria-hidden="true"><Icon name="bubble" size={22} /></span>
      <span class="lbl">{chatOpen ? "Hide chat" : "Open chat"}</span>
    </button>
    {#if busy}
      <button type="button" role="menuitem" class="bad" onclick={onstop} title={shortcutLabel("stop_all") || undefined}>
        <span class="ic" aria-hidden="true"><Icon name="stop" size={22} /></span>
        <span class="lbl">Stop all</span>
      </button>
    {/if}
    {#if onToggleWatches && watchesActive !== null}
      <button type="button" role="menuitem" onclick={onToggleWatches}>
        <span class="ic" aria-hidden="true"><Icon name={watchesActive ? "pause" : "play"} size={22} /></span>
        <span class="lbl">{watchesActive ? "Pause automations" : "Resume automations"}</span>
      </button>
    {/if}
    <button type="button" role="menuitem" onclick={onsleep} disabled={!canSleep} title={canSleep ? undefined : "Busy right now"}>
      <span class="ic" aria-hidden="true"><Icon name="sleep" size={22} /></span>
      <span class="lbl">Sleep now</span>
    </button>
    <button type="button" role="menuitem" onclick={onsettings}>
      <span class="ic" aria-hidden="true"><Icon name="gear" size={22} /></span>
      <span class="lbl">Settings</span>
    </button>
    <hr />
    <button type="button" role="menuitem" class="bad" onclick={onquit}>
      <span class="ic" aria-hidden="true"><Icon name="power" size={22} /></span>
      <span class="lbl">Quit SPA</span>
    </button>
  </div>
</div>

<style>
  .menu {
    width: 100%;
    max-width: 224px;
    max-height: calc(100vh - 12px);
    display: flex;
    flex-direction: column;
    background: var(--paper);
    border: 2px solid var(--navy);
    box-shadow: 3px 3px 0 rgba(18, 26, 44, 0.36);
    overflow-y: auto;
    overflow-x: hidden;
  }
  .mhead {
    flex: none;
    background: var(--navy);
    color: var(--cream);
    border-bottom: 2px solid var(--navy);
  }
  .state {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    padding: 6px 10px;
    font-size: 11.5px;
    line-height: 1.25;
    min-width: 0;
  }
  .state b {
    font-size: 12px;
    letter-spacing: 0.04em;
    color: var(--gold);
    flex: none;
  }
  .model-line {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0;
    padding: 4px 10px 5px;
    background: var(--navy-2);
    color: var(--cream);
    font-size: 11px;
    font-weight: 600;
    line-height: 1.25;
    min-width: 0;
    border-top: 1px solid var(--navy-border);
  }
  .model-line.cloud {
    background: #1d3c68;
    color: #eef6ff;
  }
  .model-line.standby {
    color: var(--line);
  }
  .what {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
    flex: 1;
    color: inherit;
  }
  .led {
    width: 8px;
    height: 8px;
    flex: none;
    background: #8a826f;
  }
  .led.ok,
  .led.local {
    background: #8fd18f;
  }
  .led.work {
    background: var(--gold);
    animation: blink 1s steps(2) infinite;
  }
  .led.ask {
    background: #ff9b6a;
  }
  .led.notice {
    background: #6aa8e8;
  }
  .led.error {
    background: #e0605a;
  }
  .led.cloud {
    background: #6aa8e8;
    box-shadow: 0 0 0 1px #eef6ff;
  }
  .led.standby {
    background: #8a826f;
  }
  @keyframes blink {
    50% {
      opacity: 0.35;
    }
  }
  .items {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 4px;
  }
  .menu button {
    display: grid;
    grid-template-columns: 24px minmax(0, 1fr);
    align-items: center;
    gap: 8px;
    width: 100%;
    min-height: 32px;
    padding: 4px 8px 4px 6px;
    border: 0;
    background: transparent;
    color: var(--navy);
    font-size: 13px;
    font-weight: 600;
    text-align: left;
    box-shadow: none;
  }
  .ic {
    display: grid;
    place-items: center;
    width: 24px;
    height: 22px;
    color: var(--navy);
  }
  .lbl {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .menu button:hover:not(:disabled),
  .menu button:focus-visible {
    background: var(--navy);
    color: var(--cream);
    outline: none;
    box-shadow: none;
  }
  .menu button:hover:not(:disabled) .ic,
  .menu button:focus-visible .ic {
    color: var(--gold);
  }
  .menu button:active:not(:disabled) {
    transform: none;
  }
  .menu button:disabled {
    opacity: 0.42;
  }
  .menu .bad,
  .menu .bad .ic {
    color: var(--dest);
  }
  .menu .bad:hover:not(:disabled),
  .menu .bad:focus-visible {
    background: var(--dest);
    color: #fff;
  }
  .menu .bad:hover:not(:disabled) .ic,
  .menu .bad:focus-visible .ic {
    color: #fff;
  }
  hr {
    margin: 3px 4px;
    border: 0;
    border-top: 2px dotted var(--line);
  }
  @media (prefers-reduced-motion: reduce) {
    .led.work {
      animation: none;
    }
  }
</style>
