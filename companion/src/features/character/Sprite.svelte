<script lang="ts">
  // Draws the 48×48 character at an integer scale (ADR-0023) in the user's look (the saved
  // one, or `look` for a preview), with an optional 24×24 prop. `anim` comes only from real agent events; `reaction` is a
  // one-shot response to the user's own click and hands back to `anim` when it ends.
  import sheet from "../../../assets/sprites/spa-companion.json";
  import propsUrl from "../../../assets/sprites/spa-props.png?url";
  import propSheet from "../../../assets/sprites/spa-props.json";
  import type { PresenceAnim, PresenceProp } from "../../core/presence";
  import type { Anim, Prop, Reaction } from "../../core/types";
  import { sheetFor, type Appearance } from "./appearance";
  import { look as saved } from "./look.svelte";
  import { spriteCanvasMetrics, type SpriteFrameMode } from "./spriteFrame";

  let {
    anim,
    prop = null,
    reaction = null,
    scale = 3,
    frame = "stage",
    loop = false,
    pace = 1,
    hidden = false,
    look,
    onreactionend,
  }: {
    anim: Anim | PresenceAnim;
    prop?: Prop | PresenceProp;
    reaction?: Reaction | null;
    scale?: number;
    /** "stage" reserves the desktop prop space (64x72); "portrait" draws the centered 48x48 artwork. */
    frame?: SpriteFrameMode;
    loop?: boolean; // repeat the reaction until it is cleared (e.g. while being dragged)
    pace?: number; // how much faster than drawn the frames play (legs keep up with a brisk walk)
    hidden?: boolean; // pause timers when the component or host surface is hidden
    look?: Appearance; // a look to show instead of the saved one (the settings preview)
    onreactionend?: () => void;
  } = $props();

  const metrics = $derived(spriteCanvasMetrics(scale, frame));

  type Sheet = typeof sheet;
  type Frame = Sheet["frames"][number];
  let canvas: HTMLCanvasElement;
  const propImg = new Image();
  let propReady = $state(false);
  propImg.onload = () => {
    propReady = true;
  };
  propImg.src = propsUrl;
  let img = $state<CanvasImageSource | null>(null);

  // The sheet for the look on show, composed once per look and shared (appearance.ts).
  $effect(() => {
    const want = look ?? saved.current;
    let live = true;
    sheetFor(want).then((s) => { if (live) img = s; }).catch(() => {});
    return () => { live = false; };
  });

  const mql = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
  let reduced = $state(mql?.matches ?? false);
  $effect(() => {
    if (!mql) return;
    const onChange = (e: MediaQueryListEvent) => {
      reduced = e.matches;
    };
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  });

  // Greetings play once, then the character settles into a calm loop: a pop-in repeated every
  // half second for as long as the HUD stays open is noise, not a state.
  const SETTLES_INTO: Record<string, string> = { summoned: "idle" };

  function frames(s: Sheet, tag: string): Frame[] {
    const t = s.meta.frameTags.find((f: { name: string }) => f.name === tag);
    return t ? s.frames.slice(t.from, t.to + 1) : s.frames.slice(0, 1);
  }

  $effect(() => {
    const oneShot = reaction;
    const repeat = loop;
    const speed = pace;
    const isHidden = hidden;
    const isReduced = reduced;
    const src = img;
    // Track propReady so frame 0 redraws once the prop sheet image finishes loading.
    const hasPropImg = propReady || (propImg.complete && propImg.naturalWidth > 0);
    if (!src) return;
    const m = metrics;
    const settle = oneShot ? undefined : SETTLES_INTO[anim];
    // Reduced motion shows the calm pose straight away instead of a frozen greeting frame.
    let body = frames(sheet, oneShot ?? (settle && isReduced ? settle : anim));
    const extra = m.showProp && prop && !oneShot ? frames(propSheet as Sheet, prop) : [];
    const ctx = canvas.getContext("2d")!;
    ctx.imageSmoothingEnabled = false;
    let i = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const stopTimer = () => {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    };

    const draw = (n: number) => {
      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const f = body[n % body.length].frame;
      ctx.drawImage(src, f.x, f.y, f.w, f.h, m.bodyX, m.bodyY, m.bodySize, m.bodySize);
      if (extra.length && hasPropImg) {
        const p = extra[n % extra.length].frame;
        ctx.drawImage(propImg, p.x, p.y, p.w, p.h, m.propX, m.propY, m.propSize, m.propSize);
      }
    };

    const tick = () => {
      timer = null;
      if (isHidden || document.hidden) return;
      if (oneShot && i >= body.length) {
        if (!repeat) {
          onreactionend?.();
          return;
        }
        i = 0;
      }
      if (settle && i >= body.length) {
        body = frames(sheet, settle);
        i = 0;
      }
      draw(i);
      const d = (body[i % body.length].duration ?? 200) / speed;
      i += 1;
      // Reduced motion (ADR-0021): hold frame 0 cleanly for agent states; reactions play once.
      if (isReduced && !oneShot) return;
      timer = setTimeout(tick, d);
    };

    const onVisibility = () => {
      if (document.hidden || isHidden) {
        stopTimer();
      } else if (timer === null) {
        if (isReduced && !oneShot) {
          draw(0);
        } else {
          tick();
        }
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    if (isReduced && !oneShot) {
      draw(0);
    } else if (!isHidden && !document.hidden) {
      tick();
    } else {
      // Draw frame 0 once so the canvas is never blank if unhidden later, without starting timers.
      draw(0);
    }

    return () => {
      stopTimer();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  });
</script>

<canvas
  bind:this={canvas}
  width={metrics.width}
  height={metrics.height}
  class="sprite"
></canvas>

<style>
  .sprite {
    image-rendering: pixelated;
    display: block;
  }
</style>
