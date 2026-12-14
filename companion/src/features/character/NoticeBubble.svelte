<script lang="ts" module>
  export interface ProactiveNotice {
    id: string;
    text: string;
    sourceKind: "local" | "online" | "mcp";
    sourceDomain?: string | null;
    sourceLabel?: string | null;
    createdAt?: number;
  }
</script>

<script lang="ts">
  // Dedicated interactive proactive notice card rendered in the companion's reserved side
  // room (separate from cosmetic SpeechBubble/chatter and never clipping inside the stage).
  // Wraps up to 2 lines, pauses auto-collapse on hover/focus, shows the honest source label
  // (Local / Online · domain / MCP), and exposes fixed code buttons only.
  import { onMount, untrack } from "svelte";
  import Icon from "../../ui/Icon.svelte";

  let {
    notice,
    tail = "right",
    tailBottom = null,
    autoCollapseMs = 12_000,
    onopen,
    onsnooze,
    onmute,
    oncollapse,
    ondismiss,
    onheight,
  }: {
    notice: ProactiveNotice | null;
    /** The side the character is on, where the card's pixel tail points. */
    tail?: "left" | "right";
    /** Distance in px from the card's bottom edge to the tail center (aligns with head). */
    tailBottom?: number | null;
    autoCollapseMs?: number;
    onopen?: (n: ProactiveNotice) => void;
    onsnooze?: (n: ProactiveNotice, minutes: number) => void;
    onmute?: (n: ProactiveNotice) => void;
    oncollapse?: (n: ProactiveNotice) => void;
    ondismiss?: (n: ProactiveNotice) => void;
    onheight?: (height: number) => void;
  } = $props();

  let paused = $state(false);
  let cardEl: HTMLElement | undefined = $state();

  const sourceText = $derived.by(() => {
    if (!notice) return "";
    if (notice.sourceLabel) return notice.sourceLabel;
    if (notice.sourceKind === "online") {
      return notice.sourceDomain ? `Online · ${notice.sourceDomain}` : "Online";
    }
    if (notice.sourceKind === "mcp") {
      return notice.sourceDomain ? `MCP · ${notice.sourceDomain}` : "MCP";
    }
    return "Local";
  });

  const sourceIcon = $derived(
    notice?.sourceKind === "online" ? "globe" : notice?.sourceKind === "mcp" ? "plug" : "cpu",
  );

  // Report rendered height so CompanionWindow reserves exact room beside the character.
  $effect(() => {
    const el = cardEl;
    if (!el || !onheight) return;
    const report = () => onheight(Math.ceil(el.offsetHeight));
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  });

  // Auto-collapse timer that pauses while hovered, focused, or when the window is hidden.
  // The timer effect runs once per notice; hovering only pauses and resumes it (below).
  let control: { pause: () => void; resume: () => void } | null = null;

  $effect(() => {
    const active = notice;
    const total = autoCollapseMs;
    if (!active || total <= 0) return;

    let remaining = total;
    let startedAt = Date.now();
    let timer: ReturnType<typeof setTimeout> | null = null;

    const clear = () => {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    };

    const schedule = () => {
      clear();
      if (untrack(() => paused) || document.hidden || remaining <= 0) return;
      startedAt = Date.now();
      timer = setTimeout(() => {
        timer = null;
        remaining = 0;
        (oncollapse ?? ondismiss)?.(active);
      }, remaining);
    };

    const pause = () => {
      if (timer !== null) {
        remaining = Math.max(0, remaining - (Date.now() - startedAt));
        clear();
      }
    };

    const onVisibility = () => {
      if (document.hidden) pause();
      else schedule();
    };

    document.addEventListener("visibilitychange", onVisibility);
    control = { pause, resume: schedule };
    schedule();

    return () => {
      control = null;
      clear();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  });

  $effect(() => {
    if (paused) control?.pause();
    else control?.resume();
  });

  onMount(() => {
    if (cardEl && onheight) onheight(Math.ceil(cardEl.offsetHeight));
  });
</script>

{#if notice}
  {#key notice.id}
    <section
      bind:this={cardEl}
      class="notice-card tail-{tail}"
      style={tailBottom !== null ? `--tail-bottom:${tailBottom - 5}px` : undefined}
      role="status"
      aria-live="polite"
      aria-label="Proactive notice"
      onpointerenter={() => (paused = true)}
      onpointerleave={() => (paused = false)}
      onfocusin={() => (paused = true)}
      onfocusout={() => (paused = false)}
    >
      <header class="nhead">
        <span class="src" class:online={notice.sourceKind === "online"} class:mcp={notice.sourceKind === "mcp"}>
          <Icon name={sourceIcon} size={11} />
          <span class="src-text">{sourceText}</span>
        </span>
        <button
          type="button"
          class="close-btn"
          aria-label="Dismiss notice"
          title="Dismiss"
          onclick={() => ondismiss?.(notice)}
        >
          ×
        </button>
      </header>
      <p class="ntext" title={notice.text}>{notice.text}</p>
      <div class="nactions">
        <button type="button" class="btn-open" onclick={() => onopen?.(notice)}>Open</button>
        <button type="button" class="btn-sub" onclick={() => onsnooze?.(notice, 60)}>Snooze 1h</button>
        {#if onmute}<button type="button" class="btn-sub" title="Pause this automation" onclick={() => onmute?.(notice)}>Pause</button>{/if}
      </div>
    </section>
  {/key}
{/if}

<style>
  .notice-card {
    position: relative;
    width: 100%;
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-float);
    padding: 7px 9px 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    color: var(--ink);
    animation: notice-in 200ms steps(4) both;
  }
  .notice-card::after {
    content: "";
    position: absolute;
    bottom: var(--tail-bottom, calc(50% - 5px));
    width: 6px;
    height: 10px;
    background: var(--navy);
  }
  .tail-left::after {
    left: -8px;
    clip-path: polygon(100% 0, 100% 100%, 0 50%);
  }
  .tail-right::after {
    right: -8px;
    clip-path: polygon(0 0, 0 100%, 100% 50%);
  }
  .nhead {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .src {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.02em;
    background: var(--ok-soft);
    color: var(--ok);
    border: 1px solid var(--ok);
  }
  .src.online {
    background: #e6f0fb;
    color: #1d4b82;
    border-color: #2f6f9f;
  }
  .src.mcp {
    background: var(--warn-soft);
    color: var(--warn-ink);
    border-color: var(--gold);
  }
  .src-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .close-btn {
    margin-left: auto;
    width: 18px;
    height: 18px;
    min-height: 18px;
    padding: 0;
    border: 1px solid transparent;
    background: transparent;
    color: var(--muted);
    font-size: 14px;
    font-weight: 800;
    line-height: 1;
    display: grid;
    place-items: center;
    cursor: pointer;
    box-shadow: none;
  }
  .close-btn:hover,
  .close-btn:focus-visible {
    color: var(--navy);
    background: var(--cream);
    border-color: var(--navy);
    outline: none;
  }
  .ntext {
    margin: 0;
    font-size: 11.5px;
    font-weight: 650;
    line-height: 1.35;
    color: var(--navy);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
  }
  .nactions {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-wrap: wrap;
  }
  .nactions button {
    font-size: 10.5px;
    font-weight: 750;
    padding: 2px 7px;
    min-height: 22px;
    border: 2px solid var(--navy);
    cursor: pointer;
    box-shadow: none;
  }
  .btn-open {
    background: var(--navy);
    color: var(--cream);
  }
  .btn-open:hover,
  .btn-open:focus-visible {
    background: var(--navy-2);
    outline: none;
  }
  .btn-sub {
    background: var(--paper);
    color: var(--navy);
  }
  .btn-sub:hover,
  .btn-sub:focus-visible {
    background: var(--gold-soft);
    outline: none;
  }
  @keyframes notice-in {
    from {
      opacity: 0;
      translate: 0 6px;
    }
    to {
      opacity: 1;
      translate: 0 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .notice-card {
      animation: none !important;
    }
  }
</style>
