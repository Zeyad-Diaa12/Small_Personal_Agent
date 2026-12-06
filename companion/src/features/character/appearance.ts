// The character's look (ADR-0021 note): paints the indexed sprite sheets with the user's
// colours and stacks the chosen face options and accessories, once per look, into one sheet
// every Sprite draws from. The frame layout is the same for every look (spa-companion.json).

import meta from "../../../assets/sprites/spa-appearance.json";
import defaultSheetUrl from "../../../assets/sprites/spa-companion.png?url";

const FILES = import.meta.glob("../../../assets/sprites/look/*.png", {
  eager: true, query: "?url", import: "default",
}) as Record<string, string>;

export type Color = "skin" | "hair" | "eyes" | "outfit" | "trim" | "pants" | "shoes";

export interface Appearance {
  hairstyle: string;
  outfit_style: string;
  accessories: string[];
  eye_shape: string;
  brows: string;
  blush: boolean;
  freckles: boolean;
  beard: boolean;
  skin: string;
  hair: string;
  eyes: string;
  outfit: string;
  trim: string;
  pants: string;
  shoes: string;
  beard_color: string; // "" = the hair's colour
  accessory_colors: Record<string, string>; // missing = the accessory's default colour
  // The bed (2026-12-06): headboard, quilt pattern, and its colours (missing = the default).
  bed_style: string;
  quilt_pattern: string;
  bed_colors: Record<string, string>;
  bed_decor: string[]; // any of BED_DECOR
  bed_effect: string; // one of BED_EFFECTS
}

type Defaults = Record<string, string>;
const DEFAULTS = meta.defaults as Defaults;
export const COLORS = meta.colors as Color[];
export const HAIRSTYLES = meta.hairstyles;
export const OUTFIT_STYLES = meta.outfit_styles;
export const EYE_SHAPES = meta.eye_shapes;
export const BROWS = meta.brows;
export const ACCESSORIES = meta.accessories;
export const EXCLUSIVE = meta.exclusive as string[][];
/** Brow style -> hairstyles whose fringe hides it. */
export const BROWS_HIDDEN = meta.brows_hidden as Record<string, string[]>;
export const BED_STYLES = meta.bed_styles;
export const QUILT_PATTERNS = meta.quilt_patterns;
/** The bed's colour slots: frame, quilt, quilt pattern, pillow. */
export const BED_COLORS = meta.bed_colors;
export const BED_DECOR = meta.bed_decor;
export const BED_EFFECTS = meta.bed_effects;
/** The art's default colour of a slot (a body colour, "beard" or an accessory). */
export const defaultColor = (slot: string): string => DEFAULTS[slot];

export const DEFAULT_LOOK: Appearance = {
  hairstyle: meta.hairstyles[0],
  outfit_style: meta.outfit_styles[0],
  accessories: [],
  eye_shape: meta.eye_shapes[0],
  brows: meta.brows[0],
  blush: true,
  freckles: false,
  beard: false,
  ...(Object.fromEntries(COLORS.map((c) => [c, DEFAULTS[c]])) as Record<Color, string>),
  beard_color: "",
  accessory_colors: {},
  bed_style: meta.bed_styles[0],
  quilt_pattern: meta.quilt_patterns[0],
  bed_colors: {},
  bed_decor: [],
  bed_effect: meta.bed_effects[0],
};

/** Only colours of known slots that differ from the art's default, so equal looks compare equal. */
function changedColors(given: Record<string, string> | undefined, slots: string[]) {
  return Object.fromEntries(
    Object.entries(given ?? {})
      .map(([k, v]) => [k, String(v).toLowerCase()])
      .filter(([k, v]) => slots.includes(k) && v !== DEFAULTS[k]),
  );
}

/** A look as saved by the core, with anything missing filled in from the default. */
export function normalize(a: Partial<Appearance> | null | undefined): Appearance {
  const given = (a ?? {}) as Record<string, unknown>;
  const out = Object.fromEntries(
    Object.entries(DEFAULT_LOOK).map(([k, v]) => [k, given[k] ?? v]),
  ) as unknown as Appearance;
  out.accessories = ACCESSORIES.filter((x) => a?.accessories?.includes(x));
  out.accessory_colors = changedColors(a?.accessory_colors, ACCESSORIES);
  out.bed_colors = changedColors(a?.bed_colors, BED_COLORS);
  if (!BED_STYLES.includes(out.bed_style)) out.bed_style = BED_STYLES[0];
  if (!QUILT_PATTERNS.includes(out.quilt_pattern)) out.quilt_pattern = QUILT_PATTERNS[0];
  out.bed_decor = BED_DECOR.filter((d) => a?.bed_decor?.includes(d));
  if (!BED_EFFECTS.includes(out.bed_effect)) out.bed_effect = BED_EFFECTS[0];
  return out;
}

/** The look with an accessory put on or taken off; one of an exclusive group at a time. */
export function withAccessory(a: Appearance, item: string, on: boolean): Appearance {
  const group = EXCLUSIVE.find((g) => g.includes(item)) ?? [];
  const worn = new Set(a.accessories.filter((x) => !on || x === item || !group.includes(x)));
  if (on) worn.add(item);
  else worn.delete(item);
  return { ...a, accessories: ACCESSORIES.filter((x) => worn.has(x)) };
}

/** The colour a slot is painted with in a look. */
export function colorOf(a: Appearance, slot: string): string {
  if (slot === "beard") return a.beard_color || a.hair;
  if ((COLORS as string[]).includes(slot)) return a[slot as Color];
  if (BED_COLORS.includes(slot)) return a.bed_colors?.[slot] ?? DEFAULTS[slot];
  return a.accessory_colors[slot] ?? DEFAULTS[slot];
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
  for (const slot of Object.keys(meta.slots)) {
    const chosen = colorOf(a, slot);
    if (!chosen || chosen.toLowerCase() === DEFAULTS[slot]) continue; // keep hand-tuned shades
    const roles = (meta.slots as Record<string, Record<string, string>>)[slot];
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
const MAX_LOOKS = 16; // the preview, the preset cards and the companion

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

/** The face layers a look turns on. */
function faceLayers(a: Appearance): string[] {
  const out: string[] = [];
  if (a.eye_shape !== EYE_SHAPES[0]) out.push(`eyes_${a.eye_shape}`);
  if (a.brows !== BROWS[0] && !BROWS_HIDDEN[a.brows]?.includes(a.hairstyle)) out.push(`brows_${a.brows}`);
  if (a.blush) out.push("blush");
  if (a.freckles) out.push("freckles");
  if (a.beard) out.push("beard");
  return out;
}

/** The layers of a look, bottom to top: the headboard and back accessories, the body, face
 * options, front accessories and the quilt's pattern. */
export function layerFiles(a: Appearance): string[] {
  const of = meta.layers.of as Record<string, string[]>;
  const bed = (meta.layers.bed as Record<string, string>)[a.bed_style];
  const quilt = (meta.layers.quilt as Record<string, string>)[a.quilt_pattern];
  const decor = meta.layers.decor as Record<string, string>;
  const effect = (meta.layers.effect as Record<string, string>)[a.bed_effect];
  const on = new Set([
    ...a.accessories.flatMap((acc) => of[acc] ?? []),
    ...faceLayers(a),
    ...(bed ? [bed] : []),
    ...(quilt ? [quilt] : []),
    ...a.bed_decor.map((d) => decor[d]).filter(Boolean),
    ...(effect ? [effect] : []),
  ]);
  const enabled = (layer: string) => on.has(layer);
  const file = (layer: string) => meta.layers.file.replace("{layer}", layer.replaceAll("_", "-"));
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
