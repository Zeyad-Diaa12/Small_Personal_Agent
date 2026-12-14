// Window placement and self-move guard for the transparent companion window.

import { placeNearCursor, placeWindow, type LayoutMode } from "../../platform/window";

export class WindowPlacement {
  chatLeft = $state(true);
  #busyMoving = false;
  #ignoreMovesUntil = 0;

  async ownMove<T>(fn: () => Promise<T>): Promise<T> {
    this.#busyMoving = true;
    try {
      return await fn();
    } finally {
      this.#ignoreMovesUntil = performance.now() + 250;
      this.#busyMoving = false;
    }
  }

  suppressMoves(ms = 300): void {
    this.#ignoreMovesUntil = performance.now() + ms;
  }

  shouldIgnoreMove(): boolean {
    return this.#busyMoving || performance.now() < this.#ignoreMovesUntil;
  }

  async place(opts: { chat: boolean; stageW: number; stageH: number; chatW: number; chatH: number }): Promise<void> {
    const left = await this.ownMove(() => placeWindow(opts)).catch(() => this.chatLeft);
    this.chatLeft = left;
  }

  async nearCursor(opts: {
    cursorX: number | null;
    cursorY: number | null;
    mode: LayoutMode;
    stageW: number;
    stageH: number;
    panelW?: number | null;
    panelH?: number | null;
  }): Promise<void> {
    const left = await this.ownMove(() =>
      placeNearCursor(opts.cursorX, opts.cursorY, opts.mode, opts.stageW, opts.stageH, opts.panelW, opts.panelH),
    ).catch(() => this.chatLeft);
    this.chatLeft = left;
  }
}
