<script lang="ts">
  // SPA's own pointer during computer use (ADR-0071). Rust moves this small window to the
  // control SPA is about to act on; this page only draws the arrow, the press and what kind
  // of action it is. It knows a kind of action and whether it worked, never any text.
  import { listen } from "@tauri-apps/api/event";
  import { onMount } from "svelte";

  // A 10×16 pixel arrow, drawn at ×2. o = outline, g = gold, c = light edge, b = tail shade.
  const ARROW = [
    "o.........",
    "oo........",
    "oco.......",
    "ocgo......",
    "ocggo.....",
    "ocgggo....",
    "ocggggo...",
    "ocgggggo..",
    "ocggggggo.",
    "ocgggoooo.",
    "ocgoggo...",
    "oco.obbo..",
    "oo..obbo..",
    ".....obbo.",
    ".....obbo.",
    "......oo..",
  ];
  const FILL: Record<string, string> = {
    o: "var(--night)",
    g: "var(--gold)",
    c: "var(--gold-soft)",
    b: "var(--sens)",
  };
  const pixels = ARROW.flatMap((row, y) =>
    [...row].flatMap((ch, x) => (FILL[ch] ? [{ x, y, fill: FILL[ch] }] : [])),
  );

  let action = $state("");
  let press = $state<"ok" | "fail" | null>(null);
  let pressKey = $state(0);

  onMount(() => {
    const un = [
      listen<string>("pointer-aim", (ev) => {
        action = ev.payload;
        press = null;
      }),
      listen<boolean>("pointer-done", (ev) => {
        press = ev.payload ? "ok" : "fail";
        pressKey += 1;
      }),
    ];
    return () => un.forEach((p) => void p.then((off) => off()));
  });
</script>

<div class="stage" aria-hidden="true">
  {#key pressKey}
    {#if press}
      <span class="ring" class:fail={press === "fail"}></span>
    {/if}
  {/key}
  <svg class="arrow" class:pressed={press !== null} viewBox="0 0 10 16" width="20" height="32" shape-rendering="crispEdges">
    {#each pixels as p (p.x + "," + p.y)}
      <rect x={p.x} y={p.y} width="1" height="1" fill={p.fill} />
    {/each}
  </svg>
  {#if action === "type"}
    <span class="badge">
      <svg viewBox="0 0 5 7" width="10" height="14" shape-rendering="crispEdges">
        <rect x="0" y="0" width="5" height="1" fill="var(--night)" />
        <rect x="2" y="1" width="1" height="5" fill="var(--night)" />
        <rect x="0" y="6" width="5" height="1" fill="var(--night)" />
      </svg>
    </span>
  {:else if action === "scroll"}
    <span class="badge">
      <svg viewBox="0 0 5 7" width="10" height="14" shape-rendering="crispEdges">
        <rect x="2" y="0" width="1" height="1" fill="var(--night)" />
        <rect x="1" y="1" width="3" height="1" fill="var(--night)" />
        <rect x="2" y="2" width="1" height="3" fill="var(--night)" />
        <rect x="1" y="5" width="3" height="1" fill="var(--night)" />
        <rect x="2" y="6" width="1" height="1" fill="var(--night)" />
      </svg>
    </span>
  {/if}
</div>

<style>
  .stage {
    position: fixed;
    inset: 0;
    pointer-events: none;
  }
  /* The tip is the window's point (16, 16): Rust places that point on the control. */
  .arrow {
    position: absolute;
    left: 16px;
    top: 16px;
    image-rendering: pixelated;
    filter: drop-shadow(2px 2px 0 rgba(18, 26, 44, 0.3));
    transform-origin: 0 0;
  }
  .arrow.pressed {
    animation: tap 220ms steps(3);
  }
  .badge {
    position: absolute;
    left: 38px;
    top: 40px;
    display: grid;
    place-items: center;
    width: 16px;
    height: 18px;
    background: var(--cream);
    border: 2px solid var(--night);
    box-shadow: var(--shadow-float);
  }
  .ring {
    position: absolute;
    left: 16px;
    top: 16px;
    width: 28px;
    height: 28px;
    margin: -14px 0 0 -14px;
    border: 3px solid var(--gold);
    border-radius: 50%;
    opacity: 0;
    animation: ripple 420ms ease-out;
  }
  .ring.fail {
    border-color: var(--dest);
  }
  @keyframes ripple {
    from {
      transform: scale(0.2);
      opacity: 1;
    }
    to {
      transform: scale(1);
      opacity: 0;
    }
  }
  @keyframes tap {
    50% {
      transform: scale(0.85);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .arrow.pressed,
    .ring {
      animation: none;
    }
    .ring {
      opacity: 0.8;
      transform: scale(0.7);
    }
  }
</style>
