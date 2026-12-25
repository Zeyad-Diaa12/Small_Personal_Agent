/** The core's answer to `chats.picture` (ADR-0081). */
export interface StepPicture {
  /** False once SPA has restarted, the chat was deleted or newer pictures needed the room. */
  kept: boolean;
  mime?: string;
  data?: string;
}

const TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

/** The picture as an address for an `<img>`, or null when SPA no longer has it. */
export function pictureUrl(p: StepPicture): string | null {
  if (!p.kept || !p.data || !TYPES.has(p.mime ?? "") || !/^[A-Za-z0-9+/=]+$/.test(p.data)) return null;
  return `data:${p.mime};base64,${p.data}`;
}
