<script lang="ts">
  // The chat badge: a small pixel speech bubble above the head. It shows on hover, nudges
  // when there is news, and turns gold when an approval is waiting.
  import Icon from "../../ui/Icon.svelte";

  let { alert, unread, onclick }: { alert: boolean; unread: number; onclick: () => void } = $props();
</script>

<button
  class="peek"
  class:alert
  class:news={unread > 0}
  title={alert ? "SPA needs your approval" : "Open chat"}
  aria-label={alert ? "SPA needs your approval. Open chat." : unread ? `Open chat, ${unread} new` : "Open chat"}
  {onclick}
>
  {#if alert}<Icon name="shield" size={14} />
  {:else}<span class="pdots" aria-hidden="true"><i></i><i></i><i></i></span>{/if}
  {#if unread > 0 && !alert}<span class="count">{unread > 9 ? "9+" : unread}</span>{/if}
</button>

<style>
  .peek {
    position: absolute; z-index: 3; left: var(--body-x); top: calc(var(--head-top) - 40px); translate: -50% 0;
    min-width: 34px; height: 26px; padding: 0 8px; border: 2px solid var(--navy); background: var(--surface-raised); color: var(--navy);
    display: grid; place-items: center; box-shadow: var(--shadow-float);
    opacity: 0; transition: opacity 160ms ease-out, translate 160ms ease-out;
  }
  .peek::after {
    content: ""; position: absolute; left: calc(50% - 5px); bottom: -8px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .peek::before {
    content: ""; position: absolute; left: calc(50% - 3px); bottom: -4px; width: 6px; height: 3px; background: var(--surface-raised); z-index: 1;
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  /* the stage is the window's character area */
  :global(.stage:hover) .peek, .peek:focus-visible, .peek.news, .peek.alert { opacity: 1; }
  .peek:hover { background: var(--gold-soft); translate: -50% -2px; }
  .peek:hover::before { background: var(--gold-soft); }
  .peek.news { animation: nudge 1.6s steps(2) infinite; }
  .peek.alert { background: var(--gold); animation: nudge 1s steps(2) infinite; }
  .peek.alert::before { background: var(--gold); }
  .pdots { display: inline-flex; gap: 3px; }
  .pdots i { width: 4px; height: 4px; background: currentColor; }
  .count {
    position: absolute; top: -9px; right: -9px; min-width: 16px; height: 16px; padding: 0 3px; font-size: 10px; font-weight: 800;
    line-height: 12px; text-align: center; background: var(--dest); color: #fff; border: 2px solid var(--surface-raised);
  }
  @keyframes nudge { 50% { translate: -50% -3px; } }

  @media (prefers-reduced-motion: reduce) {
    .peek { animation: none !important; }
  }
</style>
