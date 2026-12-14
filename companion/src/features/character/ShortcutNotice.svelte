<script lang="ts" module>
  import type { StatusEntry } from "../../platform/shortcuts.svelte";

  /** One startup problem with a global key (ADR-0062 §4.9). */
  export interface ShortcutProblem {
    entry: StatusEntry;
    /** The key the user saved (the fallback is `entry.combo` when temporary). */
    saved: string;
    /** The first free key the probe found, or null. */
    suggestion: string | null;
  }
</script>

<script lang="ts">
  // The card above the character when a global key didn't register at startup. It replaces
  // the old red chat bubble: a shortcut problem never enters the chat. It never takes focus,
  // never collapses on its own, and × hides it until the next start.
  import { displayCombo } from "../../platform/shortcuts.svelte";

  let {
    problem,
    tail = "left",
    tailBottom = null,
    done = null,
    working = false,
    onuse,
    onchoose,
    onclose,
    onheight,
  }: {
    problem: ShortcutProblem;
    /** The side the character is on, where the card's little tail points. */
    tail?: "left" | "right";
    /** Distance in px from the card's bottom edge to the tail center (aligns with head). */
    tailBottom?: number | null;
    /** After "Use …" worked: "{Action} is now {keys}." */
    done?: string | null;
    working?: boolean;
    onuse: (combo: string) => void;
    onchoose: () => void;
    onclose: () => void;
    onheight?: (height: number) => void;
  } = $props();

  let cardEl: HTMLElement | undefined = $state();
  $effect(() => {
    const el = cardEl;
    if (!el || !onheight) return;
    const report = () => onheight(Math.ceil(el.offsetHeight));
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  });

  const NAME = { summon: "Summon", stop_all: "Stop everything" } as const;
  const name = $derived(NAME[problem.entry.action]);
  const saved = $derived(displayCombo(problem.saved));

  const title = $derived.by(() => {
    const st = problem.entry.state;
    if (st === "temporary") return `Stop everything moved to ${displayCombo(problem.entry.combo)}`;
    if (st === "none" && problem.entry.action === "stop_all") return "Stop everything has no working keys";
    return `${name} keys aren't working`;
  });
  const body = $derived.by(() => {
    const st = problem.entry.state;
    if (st === "temporary") {
      return `Another app is using ${saved}. Until you choose, Stop everything is ${displayCombo(problem.entry.combo)}.`;
    }
    if (st === "none" && problem.entry.action === "stop_all") {
      return "Other apps are using every key SPA tried. You can still stop SPA from the tray menu or the Stop button.";
    }
    if (problem.entry.code === "refused") return `Windows didn't accept ${saved}, so ${name} is off for now.`;
    return `Another app is using ${saved}, so ${name} is off for now.`;
  });
  const suggestion = $derived(
    problem.entry.action === "stop_all" && problem.entry.state === "none" ? null : problem.suggestion,
  );
</script>

<section
  bind:this={cardEl}
  class="sc-card tail-{tail}"
  style={tailBottom !== null ? `--tail-bottom:${tailBottom - 5}px` : undefined}
  role="status"
  aria-live="polite"
  aria-label={done ?? title}
>
  {#if done}
    <p class="done">{done}</p>
  {:else}
    <header>
      <span class="bang" aria-hidden="true">!</span>
      <b>{title}</b>
      <button type="button" class="x" aria-label="Hide until next start" title="Hide until next start" onclick={onclose}>×</button>
    </header>
    <p>{body}</p>
    <div class="acts">
      {#if suggestion}
        <button type="button" class="use" disabled={working} onclick={() => onuse(suggestion)}>Use {displayCombo(suggestion)}</button>
      {/if}
      <button type="button" class="choose" onclick={onchoose}>Choose keys</button>
    </div>
  {/if}
</section>

<style>
  /* The same card as NoticeBubble: frame, 2px border, floating shadow. */
  .sc-card {
    position: relative;
    width: 100%;
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-float);
    padding: 6px 8px 7px;
    display: flex;
    flex-direction: column;
    gap: 5px;
    color: var(--ink);
    animation: sc-in 200ms steps(4) both;
  }
  /* A little pixel tail toward the character. */
  .sc-card::after {
    content: ""; position: absolute; bottom: var(--tail-bottom, calc(50% - 5px)); width: 6px; height: 10px; background: var(--navy);
  }
  .tail-left::after { left: -8px; clip-path: polygon(100% 0, 100% 100%, 0 50%); }
  .tail-right::after { right: -8px; clip-path: polygon(0 0, 0 100%, 100% 50%); }
  header { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 6px; align-items: start; }
  .bang {
    display: inline-grid; place-items: center; width: 14px; height: 14px; margin-top: 1px;
    background: var(--gold); color: var(--navy); font-size: 10px; font-weight: 900; line-height: 1;
  }
  b { font-size: 11.5px; font-weight: 800; line-height: 1.3; color: var(--navy); overflow-wrap: anywhere; }
  p { margin: 0; font-size: 11px; line-height: 1.35; color: var(--ink); overflow-wrap: anywhere; }
  .done { font-weight: 700; color: var(--ok-ink); }
  .x {
    width: 18px; height: 18px; min-height: 0; padding: 0; border: 1px solid transparent;
    background: transparent; box-shadow: none; color: var(--muted); font-size: 14px; font-weight: 800; line-height: 1;
  }
  .x:hover { color: var(--navy); background: var(--cream); border-color: var(--navy); }
  .acts { display: flex; flex-wrap: wrap; gap: 4px; }
  .acts button {
    font-size: 10.5px; font-weight: 750; padding: 2px 6px; min-height: 22px;
    border: 2px solid var(--navy); box-shadow: none;
  }
  .use { background: var(--navy); color: var(--cream); }
  .use:hover:not(:disabled) { background: var(--navy-2); }
  .choose { background: var(--paper); color: var(--navy); }
  .choose:hover { background: var(--gold-soft); }
  @keyframes sc-in {
    from { opacity: 0; translate: 0 6px; }
    to { opacity: 1; translate: 0 0; }
  }
  @media (prefers-reduced-motion: reduce) {
    .sc-card { animation: none; }
  }
</style>
