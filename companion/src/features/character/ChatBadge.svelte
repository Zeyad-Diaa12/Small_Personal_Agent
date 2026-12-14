<script lang="ts">
  // The chat badge: a small pixel speech bubble above the head. It shows on hover, nudges
  // when there is news, and turns gold when an approval or pending action is waiting.
  // Pending actions and unread notices are announced separately and deduplicated into one pip.
  import Icon from "../../ui/Icon.svelte";

  let {
    alert,
    unread,
    noticeCount = 0,
    pendingActions = 0,
    onclick,
  }: {
    alert: boolean;
    unread: number;
    noticeCount?: number;
    pendingActions?: number;
    onclick: () => void;
  } = $props();

  // Keep counts separate for screen readers/tooltips, but deduplicate into one clean badge pip.
  const hasAction = $derived(alert || pendingActions > 0);
  const combinedCount = $derived(
    alert ? pendingActions + noticeCount : unread + noticeCount + pendingActions,
  );
  const label = $derived.by(() => {
    const parts: string[] = [];
    if (alert) parts.push("approval needed");
    if (pendingActions > 0) parts.push(`${pendingActions} pending action${pendingActions === 1 ? "" : "s"}`);
    if (noticeCount > 0) parts.push(`${noticeCount} unread notice${noticeCount === 1 ? "" : "s"}`);
    if (unread > 0) parts.push(`${unread} new in chat`);
    return parts.length ? `Open chat (${parts.join(", ")})` : "Open chat";
  });
</script>

<button
  type="button"
  class="peek"
  class:alert={hasAction}
  class:news={combinedCount > 0}
  title={label}
  aria-label={label}
  {onclick}
>
  {#if hasAction}<Icon name="shield" size={14} />
  {:else}<span class="pdots" aria-hidden="true"><i></i><i></i><i></i></span>{/if}
  {#if combinedCount > 0}
    <span class="count" class:notice-only={!hasAction && unread === 0} aria-hidden="true">
      {combinedCount > 9 ? "9+" : combinedCount}
    </span>
  {/if}
</button>

<style>
  .peek {
    position: absolute;
    z-index: 3;
    left: var(--body-x);
    top: max(12px, calc(var(--head-top) - 40px));
    translate: -50% 0;
    min-width: 34px;
    height: 26px;
    padding: 0 8px;
    border: 2px solid var(--navy);
    background: var(--surface-raised);
    color: var(--navy);
    display: grid;
    place-items: center;
    box-shadow: var(--shadow-float);
    opacity: 0;
    transition: opacity 160ms ease-out, translate 160ms ease-out;
  }
  .peek::after {
    content: "";
    position: absolute;
    left: calc(50% - 5px);
    bottom: -8px;
    width: 10px;
    height: 6px;
    background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .peek::before {
    content: "";
    position: absolute;
    left: calc(50% - 3px);
    bottom: -4px;
    width: 6px;
    height: 3px;
    background: var(--surface-raised);
    z-index: 1;
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  /* the stage is the window's character area */
  :global(.stage:hover) .peek,
  .peek:focus-visible,
  .peek.news,
  .peek.alert {
    opacity: 1;
  }
  .peek:hover {
    background: var(--gold-soft);
    translate: -50% -2px;
  }
  .peek:hover::before {
    background: var(--gold-soft);
  }
  .peek.news {
    animation: nudge 1.6s steps(2) infinite;
  }
  .peek.alert {
    background: var(--gold);
    animation: nudge 1s steps(2) infinite;
  }
  .peek.alert::before {
    background: var(--gold);
  }
  .pdots {
    display: inline-flex;
    gap: 3px;
  }
  .pdots i {
    width: 4px;
    height: 4px;
    background: currentColor;
  }
  .count {
    position: absolute;
    top: -9px;
    right: -9px;
    min-width: 16px;
    height: 16px;
    padding: 0 3px;
    font-size: 10px;
    font-weight: 800;
    line-height: 12px;
    text-align: center;
    background: var(--dest);
    color: #fff;
    border: 2px solid var(--surface-raised);
  }
  .count.notice-only {
    background: var(--rev);
  }
  @keyframes nudge {
    50% {
      translate: -50% -3px;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .peek {
      animation: none !important;
    }
  }
</style>
