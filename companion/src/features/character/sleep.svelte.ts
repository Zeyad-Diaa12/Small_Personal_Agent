// Sleep and wake scene state machine for the companion character (walk -> bed -> yawn -> walk).
// Nobody waits for the scene: a wake with something to show skips the yawn, and Summon skips the
// walk home too, because the character is wanted at the cursor (ADR-0021).

import type { CompanionPrefs, Reaction } from "../../core/types";
import { sleepMove, wakeMove } from "../../platform/window";
import type { LineKind } from "./chatter";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const YAWN_MS = 580; // the whole yawn at the pace Character.svelte plays it

const BACKGROUND_EXACT = new Set([
  "model.status",
  "system.resources",
  "context.usage",
  "session.idle",
]);
const BACKGROUND_PREFIXES = ["watch.", "notice."];

/** True for routine/background/status events that must NOT reset the sleep timer or wake
 * a sleeping companion (proactive notices while asleep use `bed_notice` instead). */
export function isBackgroundEvent(method: string): boolean {
  if (!method) return false;
  if (BACKGROUND_EXACT.has(method)) return true;
  return BACKGROUND_PREFIXES.some((prefix) => method.startsWith(prefix));
}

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

  #waking: Promise<void> | null = null;
  #scene = 0; // a newer scene makes the steps left of an older one stop
  #reopenAfterWake = false;
  #hooks: SleepHooks;

  constructor(hooks: SleepHooks) {
    this.#hooks = hooks;
  }

  touch(eventMethod?: string): boolean {
    if (eventMethod && isBackgroundEvent(eventMethod)) return false;
    this.lastActive = Date.now();
    return true;
  }

  /** Handle a core event method without letting routine/background events reset sleep or wake. */
  async wakeForEvent(method: string, withChat = false): Promise<boolean> {
    if (isBackgroundEvent(method)) return false;
    this.touch();
    if (this.sleeping) {
      await this.wake(withChat, true);
      return true;
    }
    return false;
  }

  async sleep(): Promise<void> {
    if (this.sleeping || !this.#hooks.canSleep()) return;
    this.#hooks.clearMenu();
    this.#reopenAfterWake = this.#hooks.isChatOpen();
    await this.#hooks.closeChat();
    const scene = ++this.#scene;
    this.sleeping = true;
    this.#hooks.clearReaction();
    this.phase = "walk";
    await this.#hooks.ownMove(() => sleepMove(this.#hooks.corner(), !this.#hooks.reducedMotion)).catch(() => {});
    if (scene !== this.#scene) return;
    this.phase = "bed";
    this.#hooks.speak("night", true);
  }

  /** Get up and walk back. `hurry` skips the yawn, for a wake the user is waiting on. */
  async wake(withChat = false, hurry = withChat): Promise<void> {
    if (!this.sleeping) return;
    if (this.#waking) return this.#waking;
    const scene = ++this.#scene;
    this.touch();
    this.#waking = this.#getUp(scene, hurry);
    await this.#waking;
    if (scene !== this.#scene) return;
    if (withChat || this.#reopenAfterWake) await this.#hooks.openChat(!withChat);
  }

  async #getUp(scene: number, hurry: boolean): Promise<void> {
    if (this.phase === "bed" && !hurry) {
      this.phase = null;
      this.#hooks.react("yawn");
      this.#hooks.speak("morning", true, 1800);
      await wait(this.#hooks.reducedMotion ? 0 : YAWN_MS);
      if (scene !== this.#scene) return;
      this.#hooks.clearReaction();
    }
    this.phase = "walk";
    await this.#hooks.ownMove(() => wakeMove(!this.#hooks.reducedMotion)).catch(() => {});
    if (scene === this.#scene) this.#end();
  }

  /** Up at once, wherever it was, for Summon: the caller places the window right after. */
  rise(): void {
    this.touch();
    if (!this.sleeping) return;
    this.#scene += 1;
    this.#reopenAfterWake = false;
    this.#hooks.clearReaction();
    this.#end();
  }

  #end(): void {
    this.phase = null;
    this.sleeping = false;
    this.#waking = null;
  }
}
