// These are per-WebView-profile UI preferences. They never grant tools or start a download.
type WalkthroughState = "in-progress" | "finished";
const key = "spa.getting-started";
const welcomeKey = "spa.welcome";
const triedKey = "spa.first-chat";
export const FIRST_CHAT_EXAMPLE = "Give me three ideas for a quick lunch.";

export function walkthroughState(): WalkthroughState | null {
  const status = localStorage.getItem(key);
  return status === "in-progress" || status === "finished" ? status : null;
}

export function setWalkthroughState(status: WalkthroughState) {
  localStorage.setItem(key, status);
}

/** The welcome screens a new install opens with: not yet seen, partway (the step it left
 * off at), or done. Someone who finished the older walkthrough counts as done. */
export function welcomeStep(): number | "done" {
  const saved = localStorage.getItem(welcomeKey);
  if (saved === "done" || (saved === null && walkthroughState() === "finished")) return "done";
  const n = Number(saved);
  return Number.isInteger(n) && n >= 0 ? n : 0;
}

export function setWelcomeStep(step: number | "done") {
  localStorage.setItem(welcomeKey, String(step));
  if (step === "done") setWalkthroughState("finished");
}

/** Show the welcome again from its first screen (Getting started, "See the welcome again"). */
export function restartWelcome() {
  localStorage.setItem(welcomeKey, "0");
}

export const welcomeDone = () => welcomeStep() === "done";

export function firstChatTried(): boolean {
  return localStorage.getItem(triedKey) === "yes";
}

export function markFirstChatTried() {
  localStorage.setItem(triedKey, "yes");
}
