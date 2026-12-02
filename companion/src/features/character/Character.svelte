<script lang="ts">
  // The character itself: the sprite, its reaction motion and its shadow. All input goes to
  // the window through the callbacks; this component only draws (honest companion, ADR-0021).
  import type { Anim, Prop, Reaction } from "../../core/types";
  import Sprite from "./Sprite.svelte";

  let {
    anim,
    prop,
    reaction,
    bump,
    dragging,
    sleeping,
    scale,
    ondown,
    onmove,
    onup,
    onenter,
    oncontext,
    onactivate,
    onreactionend,
  }: {
    anim: Anim;
    prop: Prop;
    reaction: Reaction | null;
    bump: number;
    dragging: boolean;
    sleeping: boolean;
    scale: number;
    ondown: (e: PointerEvent) => void;
    onmove: (e: PointerEvent) => void;
    onup: () => void;
    onenter: () => void;
    oncontext: (e: MouseEvent) => void;
    onactivate: () => void;
    onreactionend: () => void;
  } = $props();
</script>

<div
  class="character"
  role="button"
  tabindex="0"
  aria-label={sleeping ? "SPA is asleep. Click to wake it." : "SPA. Double-click to open or close the chat, right-click for more."}
  onpointerdown={ondown}
  onpointermove={onmove}
  onpointerup={onup}
  onpointerenter={onenter}
  oncontextmenu={oncontext}
  onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onactivate(); } }}
>
  {#key bump}
    <div class="motion m-{reaction ?? 'none'}" class:carried={dragging}>
      <Sprite {anim} {prop} {reaction} {scale} loop={reaction === "held" && dragging} {onreactionend} />
    </div>
  {/key}
  <span class="shadow" class:far={dragging} aria-hidden="true" style="left:{7 * scale}px; width:{34 * scale}px"></span>
</div>

<style>
  .character { position: relative; cursor: grab; touch-action: none; outline: none; padding-bottom: 8px; transition: padding 300ms ease-out, opacity 700ms ease-out, filter 700ms ease-out; }
  .character:active { cursor: grabbing; }
  .character:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .motion { position: relative; z-index: 1; transform-origin: 37.5% 100%; }
  .shadow {
    position: absolute; bottom: 4px; height: 8px; background: rgba(18, 26, 44, 0.22); border-radius: 50%;
    transition: scale 200ms ease-out, opacity 200ms ease-out;
  }
  .shadow.far { scale: 0.7 1; opacity: 0.5; }

  /* Asleep in bed: the bed stands on the window's bottom edge (the taskbar in a bottom
     corner), and the whole scene dims a little. The stage (in the window) sets the class. */
  :global(.stage.asleep) .character { padding-bottom: 0; opacity: 0.72; filter: saturate(0.7) brightness(0.95); }
  :global(.stage.asleep) .character:hover { opacity: 0.92; }
  :global(.stage.asleep) .shadow { opacity: 0; }
  :global(.stage.walking) .motion { animation: stroll 480ms steps(4) infinite; }
  @keyframes stroll { 0%, 100% { translate: 0 0; } 25% { translate: 0 -3px; } 50% { translate: 0 0; } 75% { translate: 0 -3px; } }

  /* Reactions move in whole art pixels (3px at x3), so they stay pixel-crisp. */
  .m-poked { animation: hop 420ms steps(6) both; }
  .m-giggle { animation: wiggle 600ms steps(6) both; }
  .m-petted { animation: bob 880ms steps(8) both; }
  .m-dizzy { animation: sway 1100ms steps(10) both; }
  .m-held.carried { animation: dangle 880ms steps(8) infinite; }
  .m-land { animation: squash 420ms steps(5) both; }
  .m-wave { animation: bob 700ms steps(6) both; }
  .m-yawn { animation: stretch 900ms steps(6) both; }
  @keyframes hop { 0%, 100% { translate: 0 0; } 30% { translate: 0 -12px; scale: 0.97 1.04; } 60% { translate: 0 -6px; } 85% { translate: 0 0; scale: 1.04 0.96; } }
  @keyframes wiggle { 0%, 100% { translate: 0 0; } 20%, 60% { translate: -3px 0; } 40%, 80% { translate: 3px 0; } }
  @keyframes bob { 0%, 100% { translate: 0 0; } 25%, 75% { translate: 0 -6px; } 50% { translate: 0 -3px; } }
  @keyframes sway { 0%, 100% { translate: 0 0; } 20% { translate: -6px 0; } 40% { translate: 3px 0; } 60% { translate: -3px 0; } 80% { translate: 6px 0; } }
  /* carried by the scruff: lifted, swinging side to side, a little stretch at each end */
  @keyframes dangle {
    0%, 100% { translate: -6px -12px; scale: 1 1.03; }
    25% { translate: 0 -15px; scale: 1 1; }
    50% { translate: 6px -12px; scale: 1 1.03; }
    75% { translate: 0 -9px; scale: 1.02 0.98; }
  }
  @keyframes squash { 0% { scale: 1.08 0.9; } 50% { scale: 0.96 1.05; } 100% { scale: 1 1; } }
  @keyframes stretch { 0% { translate: 0 0; } 40% { translate: 0 -6px; scale: 0.97 1.05; } 100% { translate: 0 0; } }

  @media (prefers-reduced-motion: reduce) {
    .motion, :global(.stage.walking) .motion { animation: none !important; }
    .character { transition: none; }
  }
</style>
