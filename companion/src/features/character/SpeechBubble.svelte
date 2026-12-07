<script lang="ts">
  // A short word above the head (goodnight / good morning). Positioned by the window's
  // --body-x and --say-top, so it follows the head in bed too.
  let { said }: { said: { text: string; id: number } | null } = $props();
</script>

{#if said}
  {#key said.id}
    <div class="say" role="status">{said.text}</div>
  {/key}
{/if}

<style>
  .say {
    position: absolute; z-index: 5; left: var(--body-x); top: calc(var(--say-top) - 52px); translate: -50% 0;
    max-width: calc(var(--stage-w) - 12px); white-space: nowrap; padding: 5px 10px; font-size: 12px; font-weight: 800;
    color: var(--navy); background: var(--surface-raised); border: 2px solid var(--navy); box-shadow: var(--shadow-float);
    animation: say-in 260ms steps(4) both;
  }
  .say::after {
    content: ""; position: absolute; left: calc(50% - 5px); bottom: -8px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  @keyframes say-in { 0% { opacity: 0; translate: -50% 6px; scale: 0.8; } 100% { opacity: 1; translate: -50% 0; scale: 1; } }

  @media (prefers-reduced-motion: reduce) {
    .say { animation: none !important; }
  }
</style>
