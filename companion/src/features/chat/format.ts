// Display helpers for the chat: tool names, risk labels, approval scopes and arguments.

export const RISK: Record<string, { label: string; tone: string }> = {
  read_only: { label: "Read-only", tone: "ok" },
  reversible: { label: "Reversible", tone: "rev" },
  sensitive: { label: "Sensitive", tone: "sens" },
  // The card's reason says whether a deleted file goes to the Recycle Bin (ADR-0045).
  destructive: { label: "Destructive", tone: "dest" },
  unknown: { label: "Unknown risk", tone: "unk" },
};

// Each answer names what it allows: "For this task" alone did not say it allowed anything.
export const SCOPE: Record<string, string> = { once: "Allow once", task: "Allow for this task", always: "Always allow" };

export const SUGGESTIONS = [
  "What's on my Desktop?",
  "Sort the PDFs in Documents into a folder",
  "Remember that I prefer short answers",
];

/** "computer__click_button" -> "click button". */
export const label = (tool: string) => tool.replace(/^[^_]+__/, "").replaceAll("_", " ");

/** The end of a long value (paths are most telling at the end). */
export const tailOf = (s: string, n = 34) => (s.length > n ? `…${s.slice(-n)}` : s);

/** The start of the first line (error messages are most telling at the start). */
export const headOf = (s: string, n = 80) => {
  const first = s.split(/\r?\n/, 1)[0].trim();
  return first.length > n ? `${first.slice(0, n)}…` : first;
};

/** The button for one scope of an approval, naming the app or site it covers. */
export function scopeLabel(scope: string, forWhat?: string): string {
  return scope === "task" && forWhat ? `Allow ${forWhat} for this task` : (SCOPE[scope] ?? scope);
}

/** Who wrote a recalled excerpt (ADR-0034). A tool result may hold text written by others. */
export function speakerLabel(speaker: string): string {
  if (speaker === "user") return "You";
  if (speaker === "assistant") return "SPA";
  return `${label(speaker.replace(/^tool:/, ""))} result`;
}

/** When a recalled message was written: the time today, else the date and time. */
export function when(ms: number): string {
  if (!ms) return "earlier";
  const d = new Date(ms);
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return time;
  return `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${time}`;
}

/** An approval's arguments as [name, value] rows. */
export function argRows(args: Record<string, unknown>): [string, string][] {
  return Object.entries(args).filter(([key]) => !key.startsWith("_"))
    .map(([k, v]) => [k.replaceAll("_", " "), typeof v === "string" ? v : JSON.stringify(v)]);
}
