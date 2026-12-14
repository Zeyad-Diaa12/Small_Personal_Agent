// Self-contained geometry tests for sprite portrait centering and companion overlays
// (runnable with `node companion/src/features/character/overlayLayout.test.ts`).

const spriteUrl = new URL("./spriteFrame" + ".ts", import.meta.url).href;
const layoutUrl = new URL("./overlayLayout" + ".ts", import.meta.url).href;

const { spriteCanvasMetrics } = (await import(spriteUrl)) as typeof import("./spriteFrame");
const {
  MENU_ROOM_W,
  NOTICE_ROOM_W,
  computeHudTail,
  computeSideCardVertical,
  computeSideRoomRequest,
  computeSpeechPlacement,
  headCenterFromBottom,
  shouldStackOverlay,
  stageSize,
} = (await import(layoutUrl)) as typeof import("./overlayLayout");

function eq(actual: unknown, expected: unknown, label: string): void {
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a !== b) throw new Error(`Assertion failed: ${label}\n  got      ${a}\n  expected ${b}`);
}

function ok(cond: boolean, label: string): void {
  if (!cond) throw new Error(`Assertion failed: ${label}`);
}

// 1. Sprite portrait vs desktop stage geometry (4A centering + integer scaling).
for (const scale of [1, 2, 3, 4]) {
  const portrait = spriteCanvasMetrics(scale, "portrait");
  eq(portrait.width, 48 * scale, `portrait width at ${scale}x`);
  eq(portrait.height, 48 * scale, `portrait height at ${scale}x`);
  eq(portrait.bodyX, 0, `portrait bodyX at ${scale}x`);
  eq(portrait.bodyY, 0, `portrait bodyY at ${scale}x`);
  eq(portrait.showProp, false, `portrait hides desktop prop at ${scale}x`);
  eq(portrait.bodyCenterX, portrait.width / 2, `portrait centered horizontally at ${scale}x`);
  eq(portrait.bodyCenterY, portrait.height / 2, `portrait centered vertically at ${scale}x`);

  const stage = spriteCanvasMetrics(scale, "stage");
  eq(stage.width, 64 * scale, `stage width preserved at ${scale}x`);
  eq(stage.height, 72 * scale, `stage height preserved at ${scale}x`);
  eq(stage.bodyY, 24 * scale, `stage bodyY preserved at ${scale}x`);
  eq(stage.showProp, true, `stage prop preserved at ${scale}x`);
}

// 2. Speech bubble clamping & head-pointing tail at 2x and 3x.
for (const scale of [2, 3] as const) {
  const st = stageSize(scale);
  const wide = computeSpeechPlacement({
    stageW: st.width,
    bodyX: st.bodyX,
    sayTop: st.headTop,
    bubbleW: st.width - 12,
    bubbleH: 34,
  });
  ok(wide.left - (st.width - 12) / 2 >= 4, `wide speech left inside stage at ${scale}x`);
  ok(wide.left + (st.width - 12) / 2 <= st.width - 4, `wide speech right inside stage at ${scale}x`);
  ok(wide.top >= 4, `wide speech top inside stage at ${scale}x`);
  const tailScreenX = wide.left - (st.width - 12) / 2 + wide.tailX;
  ok(Math.abs(tailScreenX - st.bodyX) <= 1, `speech tail points at head within 1px at ${scale}x`);
}

// 3. Side notice/shortcut card vertical alignment & tail pointing at head within 4px.
for (const scale of [2, 3] as const) {
  for (const inBed of [false, true]) {
    const st = stageSize(scale);
    const headB = headCenterFromBottom(scale, inBed);
    const cardH = 116;
    const roomH = Math.max(st.height, cardH + 16);
    const res = computeSideCardVertical({ roomH, cardH, headFromBottom: headB });
    ok(res.cardBottom >= 6, `card bottom >= margin (${scale}x, bed=${inBed})`);
    ok(res.cardBottom + cardH <= roomH - 6, `card fits inside room (${scale}x, bed=${inBed})`);
    const tailCenterFromBottom = res.cardBottom + res.tailFromCardBottom;
    ok(
      Math.abs(tailCenterFromBottom - headB) <= 4,
      `side tail aligns with head within 4px (${scale}x, bed=${inBed}): diff=${Math.abs(tailCenterFromBottom - headB)}`,
    );
  }
}

// 4. HUD tail aligns with character head at 2x and 3x.
for (const scale of [2, 3] as const) {
  const headB = headCenterFromBottom(scale, false);
  const hud = computeHudTail({ hudWrapH: 380, headFromBottom: headB });
  const tailCenter = hud.bottom + 8;
  ok(Math.abs(tailCenter - headB) <= 1, `HUD tail center aligns with head at ${scale}x`);
}

// 5. Side room reservation for menu/notice and restoration when dismissed.
const st3 = stageSize(3);
const menuReq = computeSideRoomRequest({
  overlay: "menu",
  stageH: st3.height,
  measuredH: 290,
  fallbackChatW: 360,
  fallbackChatH: 540,
});
eq(menuReq.chat, true, "menu reserves side space");
eq(menuReq.chatW, MENU_ROOM_W, "menu uses MENU_ROOM_W");
ok(menuReq.chatH >= 302, "menu reserves measured height + padding without clipping bottom");

const noticeReq = computeSideRoomRequest({
  overlay: "notice",
  stageH: st3.height,
  measuredH: 120,
  fallbackChatW: 360,
  fallbackChatH: 540,
});
eq(noticeReq.chat, true, "notice reserves side space");
eq(noticeReq.chatW, NOTICE_ROOM_W, "notice uses NOTICE_ROOM_W");

const restored = computeSideRoomRequest({
  overlay: null,
  stageH: st3.height,
  measuredH: 0,
  fallbackChatW: 360,
  fallbackChatH: 540,
});
eq(restored.chat, false, "closing overlay restores character-only window bounds");

// 6. Narrow monitor fallback stacks overlay instead of overlapping character.
eq(shouldStackOverlay(380, st3.width, MENU_ROOM_W), true, "stacks on narrow viewport");
eq(shouldStackOverlay(800, st3.width, MENU_ROOM_W), false, "opens beside on normal viewport");

console.log("overlayLayout: all tests passed");
