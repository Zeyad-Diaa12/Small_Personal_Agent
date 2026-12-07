<script lang="ts">
  // While files are dragged over the character (ADR-0049): a word bubble over its head in the
  // character's own speech style, and a gold landing ring at its feet (not in bed), so the user
  // sees SPA is ready to catch them.
  import Icon from "../../ui/Icon.svelte";

  let {
    count, images, scale, inBed, bodyX, stageW,
  }: { count: number; images: number; scale: number; inBed: boolean; bodyX: number; stageW: number } = $props();

  // The bubble is centred over the head but kept inside the window (at small sizes it is wider
  // than the space on one side); its tail still points at the head.
  let width = $state(0);
  const left = $derived(Math.min(Math.max(bodyX, width / 2 + 2), stageW - width / 2 - 2));
  const tail = $derived(Math.min(Math.max(bodyX - left + width / 2, 10), width - 10));
</script>

{#if !inBed}
  <span class="ring" aria-hidden="true" style="width:{38 * scale}px; height:{9 * scale}px"></span>
{/if}
<div class="tag" role="status" bind:clientWidth={width} style="left:{left}px; --tail:{tail}px">
  Drop it here!
  {#if count > 0}
    <b title={`${count} ${images === count ? "image" : "item"}${count === 1 ? "" : "s"}`}>
      <Icon name={images === count ? "image" : "file"} size={11} />{count}
    </b>
  {/if}
</div>

<style>
  /* the same bubble as SpeechBubble, so the hint reads as the character talking */
  .tag {
    position: absolute; z-index: 6; top: calc(var(--say-top) - 52px); translate: -50% 0;
    display: flex; align-items: center; gap: 6px; white-space: nowrap; pointer-events: none;
    padding: 5px 8px 5px 10px; font-size: 12px; font-weight: 800;
    color: var(--navy); background: var(--surface-raised); border: 2px solid var(--navy); box-shadow: var(--shadow-float);
    animation: tag-in 260ms steps(4) both, bob 700ms 260ms steps(2) infinite alternate;
  }
  .tag::after {
    content: ""; position: absolute; left: calc(var(--tail, 50%) - 5px); bottom: -8px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .tag b {
    display: inline-flex; align-items: center; gap: 3px; padding: 0 4px; font-size: 11px; line-height: 16px;
    color: var(--navy); background: var(--gold-soft); box-shadow: inset 0 0 0 1px var(--gold);
  }
  .tag b :global(svg) { color: var(--brown); }
  @keyframes tag-in { 0% { opacity: 0; translate: -50% 6px; scale: 0.8; } 100% { opacity: 1; translate: -50% 0; scale: 1; } }
  @keyframes bob { to { translate: -50% -2px; } }

  /* a landing spot under the feet, centred on the body like the character's shadow */
  .ring {
    position: absolute; z-index: 0; left: var(--body-x); bottom: 1px; translate: -50% 0; pointer-events: none;
    border-radius: 50%; border: 2px solid var(--gold); background: rgba(246, 220, 154, 0.35);
    animation: ring 700ms steps(2) infinite alternate;
  }
  @keyframes ring { to { scale: 1.12; border-color: var(--brown); } }

  @media (prefers-reduced-motion: reduce) {
    .tag, .ring { animation: none !important; }
  }
</style>
