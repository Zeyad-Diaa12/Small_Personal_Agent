// Geometry helpers for Sprite.svelte (ADR-0023): keeps the desktop sprite's 64x72 prop
// stage intact while giving previews, thumbnails and avatars a tight, centered 48x48 portrait
// canvas without the 16px right / 24px top transparent prop padding.

export type SpriteFrameMode = "stage" | "portrait";

export const BODY_PX = 48;
export const STAGE_W_PX = 64;
export const STAGE_H_PX = 72;
export const STAGE_BODY_X_PX = 0;
export const STAGE_BODY_Y_PX = 24;
export const PROP_SIZE_PX = 24;
export const PROP_X_PX = 36;
export const PROP_Y_PX = 8;

export interface SpriteCanvasMetrics {
  width: number;
  height: number;
  bodyX: number;
  bodyY: number;
  bodySize: number;
  propX: number;
  propY: number;
  propSize: number;
  showProp: boolean;
  /** Horizontal center of the 48x48 character frame inside the canvas. */
  bodyCenterX: number;
  /** Vertical center of the 48x48 character frame inside the canvas. */
  bodyCenterY: number;
}

export function spriteCanvasMetrics(scale: number, frame: SpriteFrameMode = "stage"): SpriteCanvasMetrics {
  const s = Math.max(1, Math.round(scale));
  const portrait = frame === "portrait";
  const width = (portrait ? BODY_PX : STAGE_W_PX) * s;
  const height = (portrait ? BODY_PX : STAGE_H_PX) * s;
  const bodyX = portrait ? 0 : STAGE_BODY_X_PX * s;
  const bodyY = portrait ? 0 : STAGE_BODY_Y_PX * s;
  const bodySize = BODY_PX * s;
  return {
    width,
    height,
    bodyX,
    bodyY,
    bodySize,
    propX: PROP_X_PX * s,
    propY: PROP_Y_PX * s,
    propSize: PROP_SIZE_PX * s,
    showProp: !portrait,
    bodyCenterX: bodyX + bodySize / 2,
    bodyCenterY: bodyY + bodySize / 2,
  };
}
