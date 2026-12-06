// Sleep and wake scene state machine for the companion character (walk -> bed -> yawn -> walk).

import type { CompanionPrefs, Reaction } from "../../core/types";
import { sleepMove, wakeMove } from "../../platform/window";
import type { LineKind } from "./chatter";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export interface SleepHooks {
  canSleep: () => boolean;
  isChatOpen: () => boolean;
  closeChat: () => Promise<void>;
  openChat: (focus?: boolean) => Promise<void>;
  clearMenu: () => void;
  clearReaction: () => void;
  react: (r: Reaction) => void;
  speak: (kind: LineKind, always?: boolean, ms?: number) => void;
  ownMove: <T>(fn: () => Promise<T>) => Promise<T>;
  corner: () => CompanionPrefs["sleep_corner"];
  reducedMotion: boolean;
}

export class SleepController {
  sleeping = $state(false);
  phase = $state<"walk" | "bed" | null>(null);
  lastActive = Date.now();

  #waking = false;
  #reopenAfterWake = false;
  #hooks: SleepHooks;

  constructor(hooks: SleepHooks) {
    this.#hooks = hooks;
  }

  touch(): void {
    this.lastActive = Date.now();
  }

  async sleep(): Promise<void> {
    if (this.sleeping || !this.#hooks.canSleep()) return;
    this.#hooks.clearMenu();
    this.#reopenAfterWake = this.#hooks.isChatOpen();
    await this.#hooks.closeChat();
    this.sleeping = true;
    this.#hooks.clearReaction();
    this.phase = "walk";
    await this.#hooks.ownMove(() => sleepMove(this.#hooks.corner(), !this.#hooks.reducedMotion)).catch(() => {});
    if (!this.sleeping || this.#waking) return;
    this.phase = "bed";
    this.#hooks.speak("night", true);
  }

  async wake(withChat = false): Promise<void> {
    if (!this.sleeping || this.#waking) return;
    this.#waking = true;
    this.touch();
    if (this.phase === "bed") {
      this.phase = null;
      this.#hooks.react("yawn");
      this.#hooks.speak("morning", true, 1800);
      await wait(this.#hooks.reducedMotion ? 0 : 900);
    }
    this.phase = "walk";
    await this.#hooks.ownMove(() => wakeMove(!this.#hooks.reducedMotion)).catch(() => {});
    this.phase = null;
    this.sleeping = false;
    this.#waking = false;
    if (withChat || this.#reopenAfterWake) await this.#hooks.openChat(!withChat);
  }
}
