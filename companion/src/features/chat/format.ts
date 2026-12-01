// Display helpers for the chat: tool names, risk labels, approval scopes and arguments.

export const RISK: Record<string, { label: string; tone: string }> = {
  read_only: { label: "Read-only", tone: "ok" },
  reversible: { label: "Can be undone", tone: "rev" },
  sensitive: { label: "Sends data out", tone: "sens" },
  destructive: { label: "Cannot be undone", tone: "dest" },
  unknown: { label: "Unknown risk", tone: "unk" },
};

export const SCOPE: Record<string, string> = { once: "Allow once", task: "For this task", always: "Always" };

export const SUGGESTIONS = [
  "What's on my Desktop?",
  "Sort the PDFs in Documents into a folder",
  "Remember that I prefer short answers",
];

/** "computer__click_button" -> "click button". */
export const label = (tool: string) => tool.replace(/^[^_]+__/, "").replaceAll("_", " ");

/** The end of a long value (paths are most telling at the end). */
export const tailOf = (s: string, n = 34) => (s.length > n ? `…${s.slice(-n)}` : s);

/** An approval's arguments as [name, value] rows. */
export function argRows(args: Record<string, unknown>): [string, string][] {
  return Object.entries(args).map(([k, v]) => [k.replaceAll("_", " "), typeof v === "string" ? v : JSON.stringify(v)]);
}
