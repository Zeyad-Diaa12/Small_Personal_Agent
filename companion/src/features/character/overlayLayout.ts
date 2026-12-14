// Pure layout geometry helpers for companion overlays (menu, notices, speech, HUD tail).
// Kept DOM-free so unit tests can verify bounds, non-overlap and tail alignment across
// scales (2x/3x), both sides, monitor edges and narrow viewports.

export const MENU_W = 224;
export const MENU_GAP = 10;
export const MENU_PAD_OUTER = 6;
export const MENU_PAD_Y = 6;
export const MENU_ROOM_W = MENU_W + MENU_GAP + MENU_PAD_OUTER; // 240px total reserved width
export const MENU_DEFAULT_H = 264;

export const NOTICE_W = 248;
export const NOTICE_GAP = 10;
export const NOTICE_PAD_OUTER = 6;
export const NOTICE_ROOM_W = NOTICE_W + NOTICE_GAP + NOTICE_PAD_OUTER; // 264px total reserved width
export const NOTICE_DEFAULT_H = 156;
export const SHORTCUT_DEFAULT_H = 176;

export function stageSize(scale: number): { width: number; height: number; bodyX: number; headTop: number } {
  const s = scale === 2 ? 2 : 3;
  const width = 64 * s + 8;
  const height = 72 * s + 14;
  const bodyX = 4 + 24 * s;
  const headTop = height - 8 - 47 * s;
  return { width, height, bodyX, headTop };
}

/** Vertical distance from the bottom of the stage to the center of the character's head. */
export function headCenterFromBottom(scale: number, inBed: boolean): number {
  const s = scale === 2 ? 2 : 3;
  // Awake: 8px character bottom padding + head center at y=12 of 48px sprite (36px from feet).
  // In bed: 0px padding + sleeper head center around y=24 of 48px sprite (24px from bottom).
  return inBed ? 24 * s : 8 + 36 * s;
}

export interface SpeechPlacement {
  left: number;
  top: number;
  tailX: number;
}

/** Clamp a speech bubble inside the stage while pointing its tail straight at `bodyX`. */
export function computeSpeechPlacement(opts: {
  stageW: number;
  bodyX: number;
  sayTop: number;
  bubbleW: number;
  bubbleH: number;
  marginX?: number;
  marginTop?: number;
  gapAboveHead?: number;
}): SpeechPlacement {
  const marginX = opts.marginX ?? 4;
  const marginTop = opts.marginTop ?? 4;
  const gap = opts.gapAboveHead ?? 10;
  const w = Math.max(0, opts.bubbleW);
  const h = Math.max(0, opts.bubbleH);
  const half = w / 2;
  const minCenter = half + marginX;
  const maxCenter = opts.stageW - half - marginX;
  const left =
    minCenter <= maxCenter
      ? Math.min(Math.max(opts.bodyX, minCenter), maxCenter)
      : opts.stageW / 2;
  const tailRaw = opts.bodyX - left + half;
  const tailMin = Math.min(10, half);
  const tailMax = Math.max(tailMin, w - 10);
  const tailX = Math.min(Math.max(tailRaw, tailMin), tailMax);
  const top = Math.max(marginTop, opts.sayTop - h - gap);
  return { left, top, tailX };
}

export interface SideCardVerticalLayout {
  /** Distance from the bottom of the side room to the bottom of the card. */
  cardBottom: number;
  /** Distance from the bottom of the card to the center of its tail. */
  tailFromCardBottom: number;
}

/** Position a side notice card so its tail points directly at the character's head. */
export function computeSideCardVertical(opts: {
  roomH: number;
  cardH: number;
  headFromBottom: number;
  marginY?: number;
  tailInset?: number;
}): SideCardVerticalLayout {
  const marginY = opts.marginY ?? 6;
  const tailInset = opts.tailInset ?? 14;
  const maxBottom = Math.max(marginY, opts.roomH - opts.cardH - marginY);
  const idealBottom = opts.headFromBottom - opts.cardH / 2;
  const cardBottom = Math.min(Math.max(idealBottom, marginY), maxBottom);
  const rawTail = opts.headFromBottom - cardBottom;
  const minTail = Math.min(tailInset, opts.cardH / 2);
  const maxTail = Math.max(minTail, opts.cardH - tailInset);
  const tailFromCardBottom = Math.min(Math.max(rawTail, minTail), maxTail);
  return { cardBottom, tailFromCardBottom };
}

export interface HudTailLayout {
  /** CSS `bottom` offset for the 16px-tall HUD tail triangle. */
  bottom: number;
}

/** Compute the HUD tail's bottom offset so its center aligns with the character's head. */
export function computeHudTail(opts: {
  hudWrapH: number;
  headFromBottom: number;
  tailH?: number;
  minBottom?: number;
  headerClearance?: number;
}): HudTailLayout {
  const tailH = opts.tailH ?? 16;
  const minBottom = opts.minBottom ?? 28;
  const headerClearance = opts.headerClearance ?? 52;
  const ideal = opts.headFromBottom - tailH / 2;
  const maxBottom = Math.max(minBottom, opts.hudWrapH - headerClearance - tailH);
  return { bottom: Math.min(Math.max(ideal, minBottom), maxBottom) };
}

export interface SideRoomRequest {
  chat: boolean;
  chatW: number;
  chatH: number;
}

/** Reserve window space beside the character without covering or moving the character. */
export function computeSideRoomRequest(opts: {
  overlay: "menu" | "shortcut" | "notice" | null;
  stageH: number;
  measuredH: number;
  fallbackChatW: number;
  fallbackChatH: number;
}): SideRoomRequest {
  if (!opts.overlay) {
    return { chat: false, chatW: opts.fallbackChatW, chatH: opts.fallbackChatH };
  }
  if (opts.overlay === "menu") {
    const contentH = opts.measuredH > 0 ? opts.measuredH + MENU_PAD_Y * 2 + 4 : MENU_DEFAULT_H;
    return { chat: true, chatW: MENU_ROOM_W, chatH: Math.max(opts.stageH, contentH) };
  }
  const defaultH = opts.overlay === "shortcut" ? SHORTCUT_DEFAULT_H : NOTICE_DEFAULT_H;
  const contentH = opts.measuredH > 0 ? opts.measuredH + 16 : defaultH;
  return { chat: true, chatW: NOTICE_ROOM_W, chatH: Math.max(opts.stageH, contentH) };
}

/** Decide whether the menu fits beside the stage or must stack above/below on a narrow work area. */
export function shouldStackOverlay(viewportW: number, stageW: number, requiredSideW: number): boolean {
  return viewportW > 0 && viewportW < stageW + requiredSideW - 8;
}
