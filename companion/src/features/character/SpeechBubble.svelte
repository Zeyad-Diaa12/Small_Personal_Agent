<script lang="ts">
  // A short word above the head (goodnight / good morning). Clamped inside the stage
  // so it never clips at 2x or 3x, while its tail keeps pointing straight at the head.
  import { computeSpeechPlacement } from "./overlayLayout";

  let {
    said,
    bodyX,
    stageW,
    sayTop,
  }: {
    said: { text: string; id: number } | null;
    bodyX: number;
    stageW: number;
    sayTop: number;
  } = $props();

  let width = $state(0);
  let height = $state(0);

  const pos = $derived(
    computeSpeechPlacement({
      stageW,
      bodyX,
      sayTop,
      bubbleW: width,
      bubbleH: height,
    }),
  );
</script>

{#if said}
  {#key said.id}
    <div
      class="say"
      role="status"
      aria-live="polite"
      bind:offsetWidth={width}
      bind:offsetHeight={height}
      style="left:{pos.left}px; top:{pos.top}px; --tail:{pos.tailX}px"
    >
      {said.text}
    </div>
  {/key}
{/if}

<style>
  .say {
    position: absolute;
    z-index: 5;
    translate: -50% 0;
    max-width: calc(var(--stage-w) - 10px);
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 800;
    line-height: 1.25;
    text-align: center;
    overflow-wrap: anywhere;
    color: var(--navy);
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-float);
    animation: say-in 260ms steps(4) both;
  }
  .say::after {
    content: "";
    position: absolute;
    left: calc(var(--tail, 50%) - 5px);
    bottom: -8px;
    width: 10px;
    height: 6px;
    background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  @keyframes say-in {
    0% {
      opacity: 0;
      translate: -50% 6px;
      scale: 0.8;
    }
    100% {
      opacity: 1;
      translate: -50% 0;
      scale: 1;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .say {
      animation: none !important;
    }
  }
</style>
