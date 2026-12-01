<script lang="ts">
  // Draws the 48×48 character at an integer scale (ADR-0023) from the bundled sprite sheet,
  // with an optional 24×24 prop. `anim` comes only from real agent events; `reaction` is a
  // one-shot response to the user's own click and hands back to `anim` when it ends.
  import sheetUrl from "../../../assets/sprites/spa-companion.png?url";
  import sheet from "../../../assets/sprites/spa-companion.json";
  import propsUrl from "../../../assets/sprites/spa-props.png?url";
  import propSheet from "../../../assets/sprites/spa-props.json";
  import type { Anim, Prop, Reaction } from "../../core/types";

  let {
    anim,
    prop = null,
    reaction = null,
    scale = 3,
    loop = false,
    onreactionend,
  }: {
    anim: Anim;
    prop?: Prop;
    reaction?: Reaction | null;
    scale?: number;
    loop?: boolean; // repeat the reaction until it is cleared (e.g. while being dragged)
    onreactionend?: () => void;
  } = $props();

  type Sheet = typeof sheet;
  type Frame = Sheet["frames"][number];
  let canvas: HTMLCanvasElement;
  const img = new Image();
  const propImg = new Image();
  img.src = sheetUrl;
  propImg.src = propsUrl;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  function frames(s: Sheet, tag: string): Frame[] {
    const t = s.meta.frameTags.find((f: { name: string }) => f.name === tag);
    return t ? s.frames.slice(t.from, t.to + 1) : s.frames.slice(0, 1);
  }

  $effect(() => {
    const oneShot = reaction;
    const repeat = loop;
    const body = frames(sheet, oneShot ?? anim);
    const extra = prop && !oneShot ? frames(propSheet as Sheet, prop) : [];
    const ctx = canvas.getContext("2d")!;
    ctx.imageSmoothingEnabled = false;
    const S = 48 * scale;
    let i = 0;
    let timer: ReturnType<typeof setTimeout>;
    const draw = (n: number) => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const f = body[n % body.length].frame;
      ctx.drawImage(img, f.x, f.y, f.w, f.h, 0, 24 * scale, S, S);
      if (extra.length) {
        const p = extra[n % extra.length].frame;
        ctx.drawImage(propImg, p.x, p.y, p.w, p.h, 36 * scale, 8 * scale, 24 * scale, 24 * scale);
      }
    };
    const tick = () => {
      if (oneShot && i >= body.length) {
        if (!repeat) {
          onreactionend?.();
          return;
        }
        i = 0;
      }
      draw(i);
      const d = body[i % body.length].duration ?? 200;
      i += 1;
      // Reduced motion: hold frame 0 of agent states; still show reactions, once.
      if (reduced && !oneShot) return;
      timer = setTimeout(tick, document.hidden ? 1000 : d);
    };
    if (img.complete) tick();
    else img.onload = tick;
    return () => clearTimeout(timer);
  });
</script>

<canvas
  bind:this={canvas}
  width={64 * scale}
  height={72 * scale}
  class="sprite"
></canvas>

<style>
  .sprite {
    image-rendering: pixelated;
    display: block;
  }
</style>
