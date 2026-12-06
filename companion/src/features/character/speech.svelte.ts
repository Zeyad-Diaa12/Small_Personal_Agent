// Transient speech-bubble controller for the character's own remarks (never agent work).

import type { CompanionPrefs } from "../../core/types";
import { line, speaks, type LineKind } from "./chatter";

export class SpeechController {
  said = $state<{ text: string; id: number } | null>(null);
  #timer: ReturnType<typeof setTimeout> | null = null;

  say(text: string, ms = 2800): void {
    this.said = { text, id: Date.now() };
    if (this.#timer) clearTimeout(this.#timer);
    this.#timer = setTimeout(() => {
      this.said = null;
      this.#timer = null;
    }, ms);
  }

  speak(chatter: CompanionPrefs["chatter"], kind: LineKind, always = false, ms?: number): void {
    if (speaks(chatter, always)) this.say(line(kind), ms);
  }

  dispose(): void {
    if (this.#timer) clearTimeout(this.#timer);
    this.#timer = null;
  }
}
