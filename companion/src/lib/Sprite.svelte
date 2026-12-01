<script lang="ts">
  // Draws the 48×48 character at an integer scale (ADR-0023) from the bundled sprite sheet,
  // with an optional 24×24 prop. Frames advance only while the tab is visible.
  import sheetUrl from "../../assets/sprites/spa-companion.png?url";
  import sheet from "../../assets/sprites/spa-companion.json";
  import propsUrl from "../../assets/sprites/spa-props.png?url";
  import propSheet from "../../assets/sprites/spa-props.json";
  import type { Anim, Prop } from "./core.svelte";

  let { anim, prop = null, scale = 3 }: { anim: Anim; prop?: Prop; scale?: number } = $props();

  type Sheet = typeof sheet;
  let canvas: HTMLCanvasElement;
  const img = new Image();
  const propImg = new Image();
  img.src = sheetUrl;
  propImg.src = propsUrl;

  function frames(s: Sheet, tag: string) {
    const t = s.meta.frameTags.find((f: { name: string }) => f.name === tag);
    return t ? s.frames.slice(t.from, t.to + 1) : s.frames.slice(0, 1);
  }

  $effect(() => {
    const body = frames(sheet, anim);
    const extra = prop ? frames(propSheet as Sheet, prop) : [];
    const ctx = canvas.getContext("2d")!;
    ctx.imageSmoothingEnabled = false;
    let i = 0;
    let j = 0;
    let timer: ReturnType<typeof setTimeout>;
    const draw = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const f = body[i % body.length].frame;
      ctx.drawImage(img, f.x, f.y, f.w, f.h, 0, 24 * scale, 48 * scale, 48 * scale);
      if (extra.length) {
        const p = extra[j % extra.length].frame;
        ctx.drawImage(propImg, p.x, p.y, p.w, p.h, 36 * scale, 8 * scale, 24 * scale, 24 * scale);
      }
    };
    const tick = () => {
      draw();
      const d = body[i % body.length].duration ?? 200;
      i += 1;
      j += 1;
      timer = setTimeout(tick, document.hidden ? 1000 : d);
    };
    const start = () => tick();
    if (img.complete) start();
    else img.onload = start;
    return () => clearTimeout(timer);
  });
</script>

<canvas bind:this={canvas} width={64 * scale} height={72 * scale} class="sprite"></canvas>

<style>
  .sprite {
    image-rendering: pixelated;
    display: block;
  }
</style>
