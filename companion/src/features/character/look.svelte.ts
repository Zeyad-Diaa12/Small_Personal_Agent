// The saved look, shared by every Sprite in a window: the desktop character, the chat avatar
// and the settings mascot. Windows set it from the settings the core reports.
//
// The core starts a second or more after the window, so the last look is also kept in this
// WebView profile's storage and drawn from the first frame. The core's settings stay the
// source of truth and replace it as soon as they arrive.

import { DEFAULT_LOOK, normalize, type Appearance } from "./appearance";

const key = "spa.look";

function remembered(): Appearance {
  try {
    const saved = localStorage.getItem(key);
    return saved ? normalize(JSON.parse(saved)) : DEFAULT_LOOK;
  } catch {
    return DEFAULT_LOOK;
  }
}

class Look {
  current = $state<Appearance>(remembered());

  set(a: Partial<Appearance> | null | undefined): void {
    const next = normalize(a);
    const text = JSON.stringify(next);
    if (text !== JSON.stringify(this.current)) this.current = next;
    try {
      if (localStorage.getItem(key) !== text) localStorage.setItem(key, text);
    } catch {
      /* storage full or blocked: the look still shows, only later on the next start */
    }
  }
}

export const look = new Look();
