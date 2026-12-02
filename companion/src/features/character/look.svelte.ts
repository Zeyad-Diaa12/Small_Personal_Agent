// The saved look, shared by every Sprite in a window: the desktop character, the chat avatar
// and the settings mascot. Windows set it from the settings the core reports.

import { DEFAULT_LOOK, normalize, type Appearance } from "./appearance";

class Look {
  current = $state<Appearance>(DEFAULT_LOOK);

  set(a: Partial<Appearance> | null | undefined): void {
    const next = normalize(a);
    if (JSON.stringify(next) !== JSON.stringify(this.current)) this.current = next;
  }
}

export const look = new Look();
