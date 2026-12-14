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
    opacity = 100,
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
    /** How solid the character is, in percent; solid under the mouse and while carried. */
    opacity?: number;
    ondown: (e: PointerEvent) => void;
    onmove: (e: PointerEvent) => void;
    onup: () => void;
    onenter: () => void;
    oncontext: (e: MouseEvent) => void;
    onactivate: () => void;
    onreactionend: () => void;
  } = $props();

  // Carried along while the mouse button is held: loops until it is let go.
  const looping = $derived(dragging && (reaction === "held" || reaction === "carried" || reaction === "zoom"));
</script>

<div
  class="character"
  class:solid={dragging}
  style="--alpha:{Math.max(30, Math.min(100, opacity)) / 100}"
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
      <Sprite {anim} {prop} {reaction} {scale} pace={reaction === "yawn" ? 2 : anim === "walk" ? 1.7 : 1} loop={looping} {onreactionend} />
    </div>
  {/key}
  <span class="shadow" class:far={dragging} aria-hidden="true" style="left:{7 * scale}px; width:{34 * scale}px"></span>
</div>

<style>
  .character {
    position: relative; cursor: grab; touch-action: none; outline: none; padding-bottom: 8px;
    opacity: var(--alpha, 1);
    transition: padding 300ms ease-out, opacity 400ms ease-out, filter 700ms ease-out;
  }
  /* the user's opacity setting: solid again under the mouse, while carried or focused */
  .character:hover, .character.solid, .character:focus-visible { opacity: 1; transition-duration: 300ms, 150ms, 700ms; }
  .character:active { cursor: grabbing; }
  .character:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .motion { position: relative; z-index: 1; transform-origin: 37.5% 100%; }
  .shadow {
    position: absolute; bottom: 4px; height: 8px; background: rgba(18, 26, 44, 0.22); border-radius: 50%;
    transition: scale 200ms ease-out, opacity 200ms ease-out;
  }
  .shadow.far { scale: 0.7 1; opacity: 0.5; }

  /* Asleep in bed: the bed stands on the window's bottom edge (the taskbar in a bottom
     corner), the scene dims into night colours, and a soft moonlit glow breathes behind the
     bed. The stage (in the window) sets the class. */
  :global(.stage.asleep) .character {
    padding-bottom: 0; opacity: calc(var(--alpha, 1) * 0.78);
    filter: saturate(0.72) brightness(0.93) hue-rotate(-8deg);
  }
  :global(.stage.asleep) .character:hover { opacity: 0.94; filter: saturate(0.85) brightness(0.98); }
  :global(.stage.asleep) .shadow { opacity: 0; }
  .character::before {
    content: ""; position: absolute; left: 4%; right: 22%; bottom: 0; height: 70%;
    border-radius: 50% 50% 0 0; pointer-events: none; opacity: 0;
    background: radial-gradient(ellipse at 50% 70%, rgba(150, 160, 230, 0.28), rgba(150, 160, 230, 0) 70%);
    transition: opacity 1200ms ease-out;
  }
  :global(.stage.asleep) .character::before { opacity: 1; animation: moonglow 3600ms ease-in-out infinite; }
  @keyframes moonglow { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
  :global(.stage.walking) .motion { animation: stroll 280ms steps(4) infinite; }
  @keyframes stroll { 0%, 100% { translate: 0 0; } 25% { translate: 0 -3px; } 50% { translate: 0 0; } 75% { translate: 0 -3px; } }

  /* Reactions move in whole art pixels (3px at x3), so they stay pixel-crisp. */
  .m-poked { animation: hop 420ms steps(6) both; }
  .m-giggle { animation: wiggle 600ms steps(6) both; }
  .m-petted { animation: bob 880ms steps(8) both; }
  .m-dizzy { animation: sway 1100ms steps(10) both; }
  .m-held.carried { animation: dangle 880ms steps(8) infinite; }
  .m-land { animation: squash 420ms steps(5) both; }
  .m-wave { animation: bob 700ms steps(6) both; }
  .m-yawn { animation: stretch 580ms steps(6) both; }
  .m-surprised { animation: startle 640ms steps(7) both; }
  .m-laugh { animation: rattle 880ms steps(8) both; }
  .m-love { animation: float 1200ms steps(8) both; }
  .m-cheer { animation: hop2 800ms steps(8) both; }
  .m-carried.carried { animation: ride 1040ms steps(8) infinite; }
  .m-dance { animation: groove 1120ms steps(8) both; }
  .m-shy { animation: shy-sway 920ms steps(6) both; }
  .m-proud { animation: proud-pop 960ms steps(6) both; }
  .m-zoom.carried { animation: swoop 880ms steps(8) infinite; }
  .m-flop { animation: flop-bounce 760ms steps(6) both; }
  @keyframes groove {
    0%, 100% { translate: 0 0; }
    15% { translate: -3px -6px; }
    30% { translate: 0 0; }
    50% { translate: 3px -6px; }
    65% { translate: 0 0; }
    82% { translate: -3px -3px; }
  }
  @keyframes shy-sway {
    0%, 100% { translate: 0 0; }
    25% { translate: -3px 0; scale: 0.98 1.01; }
    55% { translate: 3px 0; scale: 0.98 1.01; }
    80% { translate: -3px 0; }
  }
  @keyframes proud-pop {
    0%, 100% { translate: 0 0; scale: 1 1; }
    20% { translate: 0 -9px; scale: 1.05 1.05; }
    55% { translate: 0 -6px; scale: 1.03 1.03; }
    80% { translate: 0 0; scale: 1.04 0.96; }
  }
  @keyframes swoop {
    0%, 100% { translate: -6px -18px; rotate: -5deg; }
    25% { translate: 3px -21px; rotate: 3deg; }
    50% { translate: 9px -15px; rotate: 6deg; }
    75% { translate: 0px -18px; rotate: -2deg; }
  }
  @keyframes flop-bounce {
    0% { scale: 1.12 0.86; translate: 0 3px; }
    30% { scale: 0.94 1.06; translate: 0 -9px; }
    55% { scale: 1.06 0.94; translate: 0 0; }
    78% { scale: 0.98 1.03; translate: 0 -3px; }
    100% { scale: 1 1; translate: 0 0; }
  }
  @keyframes startle { 0%, 100% { translate: 0 0; } 20% { translate: 0 -15px; scale: 0.95 1.07; } 50% { translate: 0 -6px; } 75% { translate: 0 0; scale: 1.06 0.94; } }
  @keyframes rattle { 0%, 100% { translate: 0 0; } 12%, 62% { translate: -3px -3px; } 37%, 87% { translate: 3px 0; } 25%, 75% { translate: 0 -3px; } }
  @keyframes float { 0%, 100% { translate: 0 0; } 30% { translate: 0 -6px; scale: 1.03 1.03; } 60% { translate: 0 -9px; } 85% { translate: 0 -3px; } }
  @keyframes hop2 { 0%, 50%, 100% { translate: 0 0; } 20%, 70% { translate: 0 -12px; scale: 0.97 1.04; } 45%, 95% { scale: 1.04 0.96; } }
  /* happily along for the ride: a big, easy swing, higher at the middle */
  @keyframes ride {
    0%, 100% { translate: -9px -12px; }
    25% { translate: 0 -18px; scale: 1.02 0.99; }
    50% { translate: 9px -12px; }
    75% { translate: 0 -15px; scale: 1.02 0.99; }
  }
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
    .motion, :global(.stage.walking) .motion, .character::before { animation: none !important; }
    .character { transition: none; }
  }
</style>
