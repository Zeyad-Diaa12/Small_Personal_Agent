// What the user attaches to a message (ADR-0049). Images are shrunk here to at most 1280
// pixels on the longest side and sent as JPEG; files and folders go as their full paths, which
// SPA reads with its own tools. Nothing here is stored: thumbnails are object URLs, released
// when the attachment is removed or sent.

import type { AttachmentWire } from "../../core/types";

export const MAX_IMAGES = 4;
export const MAX_FILES = 10;
const MAX_SIDE = 1280;
const MAX_BYTES = 650_000; // under the core's 700 KB limit, so 4 images fit in one message
const IMAGE_FILE = /\.(png|jpe?g|gif|bmp|webp)$/i;

export interface Draft {
  id: number;
  kind: "image" | "file";
  name: string;
  path?: string;
  data?: string; // base64 JPEG, images only
  thumb?: string; // object URL for the chip
}

let nextId = 0;

export const isImageFile = (path: string) => IMAGE_FILE.test(path);
export const baseName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path;

export const fileDraft = (path: string): Draft => ({ id: ++nextId, kind: "file", name: baseName(path), path });

/** Free a removed or sent attachment's thumbnail. */
export function release(d: Draft): void {
  if (d.thumb) URL.revokeObjectURL(d.thumb);
}

export function toWire(d: Draft): AttachmentWire {
  return d.kind === "image"
    ? { kind: "image", mime: "image/jpeg", data: d.data ?? "", name: d.name }
    : { kind: "file", path: d.path ?? "" };
}

function encode(canvas: HTMLCanvasElement, quality: number): Promise<Blob> {
  return new Promise((ok, fail) =>
    canvas.toBlob((b) => (b ? ok(b) : fail(new Error("SPA could not read that image."))), "image/jpeg", quality),
  );
}

async function base64(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

/** Shrink an image to at most 1280 px on its longest side and encode it as JPEG. */
export async function shrinkImage(source: Blob, name: string): Promise<Draft> {
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(source);
  } catch {
    throw new Error("SPA could not read that image.");
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("SPA could not read that image.");
  ctx.fillStyle = "#fff"; // JPEG has no transparency: see-through parts turn white, not black
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  let jpeg = await encode(canvas, 0.9);
  for (const q of [0.75, 0.6, 0.45]) if (jpeg.size > MAX_BYTES) jpeg = await encode(canvas, q);
  if (jpeg.size > MAX_BYTES) throw new Error("That image is too big to send.");
  return { id: ++nextId, kind: "image", name, data: await base64(jpeg), thumb: URL.createObjectURL(jpeg) };
}
