// This is a per-WebView-profile UI preference. It never grants tools or starts a download.
type WalkthroughState = "in-progress" | "finished";
const key = "spa.getting-started";
export const FIRST_CHAT_EXAMPLE = "Give me three ideas for a quick lunch.";

export function walkthroughState(): WalkthroughState | null {
  const status = localStorage.getItem(key);
  return status === "in-progress" || status === "finished" ? status : null;
}

export function setWalkthroughState(status: WalkthroughState) {
  localStorage.setItem(key, status);
}
