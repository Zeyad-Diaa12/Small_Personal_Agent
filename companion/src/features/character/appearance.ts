// The character's look (ADR-0021 note): paints the indexed sprite sheets with the user's
// colours and stacks the chosen accessories, once per look, into one sheet every Sprite draws
// from. The frame layout is the same for every look (spa-companion.json).

import meta from "../../../assets/sprites/spa-appearance.json";
import defaultSheetUrl from "../../../assets/sprites/spa-companion.png?url";

const FILES = import.meta.glob("../../../assets/sprites/look/*.png", {
  eager: true, query: "?url", import: "default",
}) as Record<string, string>;

export interface Appearance {
  hairstyle: string;
  outfit_style: string;
  accessories: string[];
  skin: string;
  hair: string;
  eyes: string;
  outfit: string;
  trim: string;
  pants: string;
  shoes: string;
  accessory: string;
}

export type Slot = keyof typeof meta.defaults;
export const SLOTS = Object.keys(meta.defaults) as Slot[];
export const HAIRSTYLES = meta.hairstyles;
export const OUTFIT_STYLES = meta.outfit_styles;
export const ACCESSORIES = meta.accessories;

export const DEFAULT_LOOK: Appearance = {
  hairstyle: meta.hairstyles[0],
  outfit_style: meta.outfit_styles[0],
  accessories: [],
  ...meta.defaults,
};

/** A look as saved by the core, with anything missing filled in from the default. */
export function normalize(a: Partial<Appearance> | null | undefined): Appearance {
  return { ...DEFAULT_LOOK, ...(a ?? {}), accessories: [...(a?.accessories ?? [])] };
}

const keyOf = (a: Appearance) => JSON.stringify(normalize(a));
export const isDefault = (a: Appearance) => keyOf(a) === keyOf(DEFAULT_LOOK);

// ---- colours ---------------------------------------------------------------------------

type RGB = [number, number, number];
type HSL = [number, number, number];

const rgb = (hex: string): RGB => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as RGB;

function toHsl([r, g, b]: RGB): HSL {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

function toRgb([h, s, l]: HSL): RGB {
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [f(0), f(8), f(4)].map((v) => Math.round(v * 255)) as RGB;
}

const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));

/** A role's colour for a new base, keeping the relation the default shades have to their
 * default base: the same hue turn and saturation change, and lightness scaled in proportion
 * (towards black for shadows and outlines, towards white for highlights). */
function shade(base: RGB, defaultBase: RGB, defaultRole: RGB): RGB {
  const [bh, bs, bl] = toHsl(base);
  const [dh, ds, dl] = toHsl(defaultBase);
  const [rh, rs, rl] = toHsl(defaultRole);
  const l = rl <= dl ? bl * (dl ? rl / dl : 1) : bl + (1 - bl) * ((rl - dl) / (1 - dl || 1));
  const h = (bh + (rh - dh) + 360) % 360;
  return toRgb([h, clamp(bs + (rs - ds)), clamp(l, 0.02, 0.98)]);
}

/** The colour of every palette key for a look: defaults, with the chosen slots repainted. */
export function paletteFor(a: Appearance): RGB[] {
  const colours = new Map<string, RGB>(Object.entries(meta.palette).map(([k, hex]) => [k, rgb(hex)]));
  for (const slot of SLOTS) {
    const chosen = a[slot];
    if (!chosen || chosen.toLowerCase() === meta.defaults[slot]) continue; // keep hand-tuned shades
    const roles = meta.slots[slot] as Record<string, string>;
    const defaultBase = rgb(meta.palette[roles.base[0] as keyof typeof meta.palette]);
    for (const [role, keys] of Object.entries(roles)) {
      for (const key of keys) {
        const def = rgb(meta.palette[key as keyof typeof meta.palette]);
        colours.set(key, role === "base" ? rgb(chosen) : shade(rgb(chosen), defaultBase, def));
      }
    }
  }
  return [...meta.keys].map((k) => colours.get(k) ?? [255, 0, 255]);
}

// ---- sheets ----------------------------------------------------------------------------

const indexCache = new Map<string, Promise<{ w: number; h: number; px: Uint8ClampedArray }>>();
const sheetCache = new Map<string, Promise<CanvasImageSource>>();
const MAX_LOOKS = 6;

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`could not load ${url}`));
    img.src = url;
  });
}

function indexed(file: string) {
  let got = indexCache.get(file);
  if (!got) {
    const url = FILES[`../../../assets/sprites/${file}`];
    if (!url) throw new Error(`no sprite sheet ${file}`);
    got = loadImage(url).then((img) => {
      const c = document.createElement("canvas");
      c.width = img.width;
      c.height = img.height;
      const ctx = c.getContext("2d", { willReadFrequently: true })!;
      ctx.drawImage(img, 0, 0);
      return { w: img.width, h: img.height, px: ctx.getImageData(0, 0, img.width, img.height).data };
    });
    indexCache.set(file, got);
  }
  return got;
}

/** The layers of a look, bottom to top: back accessories, the body, front accessories. */
export function layerFiles(a: Appearance): string[] {
  const on = new Set(a.accessories);
  const of = meta.layers.of as Record<string, string[]>;
  const enabled = (layer: string) => [...on].some((acc) => of[acc]?.includes(layer));
  const file = (layer: string) => meta.layers.file.replace("{layer}", layer.replace("_", "-"));
  return [
    ...meta.layers.back.filter(enabled).map(file),
    meta.body.replace("{hairstyle}", a.hairstyle).replace("{outfit_style}", a.outfit_style),
    ...meta.layers.front.filter(enabled).map(file),
  ];
}

async function compose(a: Appearance): Promise<CanvasImageSource> {
  if (isDefault(a)) return loadImage(defaultSheetUrl);
  const layers = await Promise.all(layerFiles(a).map(indexed));
  const { w, h } = layers[0];
  const colours = paletteFor(a);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  const out = ctx.createImageData(w, h);
  for (const { px } of layers) {
    for (let i = 0; i < px.length; i += 4) {
      if (px[i + 3] === 0) continue;
      const [r, g, b] = colours[px[i]];
      out.data[i] = r;
      out.data[i + 1] = g;
      out.data[i + 2] = b;
      out.data[i + 3] = 255;
    }
  }
  ctx.putImageData(out, 0, 0);
  return canvas;
}

/** The sprite sheet of a look, composed once and shared by every Sprite showing it. */
export function sheetFor(a: Appearance): Promise<CanvasImageSource> {
  const key = keyOf(a);
  let got = sheetCache.get(key);
  if (!got) {
    got = compose(normalize(a));
    sheetCache.set(key, got);
    got.catch(() => sheetCache.delete(key));
    if (sheetCache.size > MAX_LOOKS) sheetCache.delete(sheetCache.keys().next().value!);
  }
  return got;
}
