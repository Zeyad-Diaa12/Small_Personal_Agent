<script lang="ts">
  // Dropped files flying in (ADR-0049): small cards lift at the drop point and fly into the
  // character's hands or the chat's message box, then a burst of sparkles shows they landed.
  // Driven only by the user's own drop. With reduced motion it ends at once.
  import { onMount } from "svelte";
  import Icon from "../../ui/Icon.svelte";

  let {
    from,
    to,
    kinds,
    onend,
  }: {
    from: { x: number; y: number };
    to: { x: number; y: number };
    kinds: ("image" | "file")[];
    onend: () => void;
  } = $props();

  const FLY_MS = 520;
  const BURST_MS = 360;
  let stack: HTMLDivElement | undefined = $state();
  let landed = $state(false);
  const cards = $derived(kinds.slice(0, 3));
  const SPARKS = [0, 45, 90, 135, 180, 225, 270, 315];

  onMount(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || !stack) {
      onend();
      return;
    }
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const flight = stack.animate(
      [
        { transform: "translate(-50%, -50%) scale(1) rotate(-6deg)", opacity: 1 },
        { transform: "translate(-50%, calc(-50% - 16px)) scale(1.12) rotate(0deg)", opacity: 1, offset: 0.25 },
        { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(0.3) rotate(10deg)`, opacity: 0.35 },
      ],
      { duration: FLY_MS, easing: "cubic-bezier(0.45, 0, 0.8, 0.4)", fill: "forwards" },
    );
    let timer: ReturnType<typeof setTimeout> | undefined;
    flight.onfinish = () => {
      landed = true;
      timer = setTimeout(onend, BURST_MS);
    };
    return () => {
      flight.cancel();
      if (timer) clearTimeout(timer);
    };
  });
</script>

<div class="layer" aria-hidden="true">
  {#if !landed}
    <div class="stack" bind:this={stack} style="left:{from.x}px; top:{from.y}px">
      {#each cards as kind, i (i)}
        <span class="card" style="--i:{i}"><Icon name={kind} size={11} /></span>
      {/each}
      {#if kinds.length > 1}<b>{kinds.length}</b>{/if}
    </div>
  {:else}
    <div class="burst" style="left:{to.x}px; top:{to.y}px">
      {#each SPARKS as angle (angle)}
        <i style="--a:{angle}deg"></i>
      {/each}
    </div>
  {/if}
</div>

<style>
  .layer { position: fixed; inset: 0; z-index: 50; pointer-events: none; overflow: hidden; }
  .stack { position: absolute; width: 28px; height: 32px; }
  .card {
    position: absolute; left: calc(var(--i) * 4px); top: calc(var(--i) * -4px); width: 24px; height: 28px;
    display: grid; place-items: center; color: var(--gold);
    background: var(--cream); border: 2px solid var(--navy); box-shadow: 2px 2px 0 rgba(18, 26, 44, 0.3);
  }
  .stack b {
    position: absolute; right: -10px; top: -12px; min-width: 16px; padding: 0 3px; text-align: center;
    font-size: 10.5px; line-height: 16px; color: var(--navy); background: var(--gold); border: 2px solid var(--navy);
  }
  .burst { position: absolute; width: 0; height: 0; }
  .burst i {
    position: absolute; left: -3px; top: -3px; width: 6px; height: 6px; background: var(--gold);
    box-shadow: 0 0 0 1px var(--navy); rotate: var(--a);
    animation: spark 360ms steps(4) forwards;
  }
  @keyframes spark {
    from { transform: translateX(4px) scale(1); opacity: 1; }
    to { transform: translateX(26px) scale(0.4); opacity: 0; }
  }
</style>
