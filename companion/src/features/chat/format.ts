// Display helpers for the chat: tool names, risk labels, approval scopes, arguments, and row grouping.
import type { ChatItem } from "../../core/types";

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

/** The button for one scope of an approval, naming the app, site, or folder it covers. */
export function scopeLabel(scope: string, forWhat?: string): string {
  return scope === "task" && forWhat ? `Allow ${forWhat} for this task` : (SCOPE[scope] ?? scope);
}

/** The folder a read-outside-allowed-folders approval covers for this task, if any (ADR-0073). */
export function approvalFolder(a: { for_folder?: string; grant?: string; reason?: string }): string | undefined {
  if (typeof a.for_folder === "string" && a.for_folder.trim()) return a.for_folder.trim();
  if (typeof a.grant === "string" && a.grant.startsWith("read:")) {
    const rest = a.grant.slice("read:".length).trim();
    if (rest) return rest;
  }
  const m =
    typeof a.reason === "string"
      ? a.reason.match(/^(.+?) is outside your allowed folders; for this task covers it and its subfolders\b/i)
      : null;
  return m?.[1]?.trim() || undefined;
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

/** An argument's name to read. One that starts with an underscore stays as it is: SPA's own notes
 * never reach the companion, so it is really sent and must not look like something else. */
function argName(key: string): string {
  return key.startsWith("_") ? key : key.replaceAll("_", " ");
}

/** An approval's arguments as [name, value] rows, every one of them (ADR-0073). */
export function argRows(args: Record<string, unknown>): [string, string][] {
  return Object.entries(args)
    .map(([k, v]) => [argName(k), typeof v === "string" ? v : JSON.stringify(v)]);
}

export interface FormattedArg {
  key: string;
  value: string;
  multiline: boolean;
}

/** Structured argument rows for approval cards and step details, pretty-printing nested JSON. */
export function formattedArgs(args: Record<string, unknown> | undefined): FormattedArg[] {
  if (!args || typeof args !== "object") return [];
  return Object.entries(args)
    .map(([key, v]) => {
      if (typeof v === "string") {
        return { key: argName(key), value: v, multiline: v.includes("\n") || v.length > 72 };
      }
      if (v !== null && typeof v === "object") {
        const pretty = JSON.stringify(v, null, 2);
        return { key: argName(key), value: pretty, multiline: pretty.includes("\n") || pretty.length > 60 };
      }
      return { key: argName(key), value: String(v), multiline: false };
    });
}

const FILE_TOOLS = new Set([
  "read_file", "write_file", "append_to_file", "edit_file", "delete_file",
  "list_folder", "create_folder", "search_files", "copy_file", "move_file", "open_file",
]);

/** Clean, human-readable one-line summary for a tool call header (never mid-JSON gibberish). */
export function summarizeToolCall(tool: string, args: Record<string, unknown> | undefined): string {
  if (!args || typeof args !== "object") return "";
  const entries = Object.entries(args);
  if (!entries.length) return "";

  if (tool === "run_command" && typeof args.command === "string") {
    return headOf(args.command, 64);
  }
  if (FILE_TOOLS.has(tool)) {
    const p = args.path ?? args.source ?? args.folder ?? args.destination;
    if (typeof p === "string" && p.trim()) return tailOf(p.trim(), 42);
  }
  if (typeof args.url === "string" && args.url.trim()) {
    return headOf(args.url.trim().replace(/^https?:\/\//i, ""), 52);
  }
  if (typeof args.query === "string" && args.query.trim()) {
    return headOf(args.query.trim(), 52);
  }
  if (typeof args.name === "string" && args.name.trim()) {
    return headOf(args.name.trim(), 48);
  }

  // Extract meaningful hints from nested MCP tool payloads (e.g. tools: [{tool_slug/name, ...}]).
  const hints: string[] = [];
  for (const [k, v] of entries) {
    if (typeof v === "string" && v.trim()) {
      hints.push(entries.length === 1 ? headOf(v.trim(), 56) : `${k}: ${headOf(v.trim(), 28)}`);
    } else if (typeof v === "number" || typeof v === "boolean") {
      hints.push(`${k}: ${v}`);
    } else if (Array.isArray(v) && v.length > 0) {
      const names = v
        .map((item) => {
          if (typeof item === "string") return item;
          if (item && typeof item === "object") {
            const obj = item as Record<string, unknown>;
            const picked = obj.tool_slug ?? obj.slug ?? obj.name ?? obj.toolkit ?? obj.action;
            if (typeof picked === "string" && picked.trim()) return picked.trim();
          }
          return null;
        })
        .filter((x): x is string => Boolean(x));
      if (names.length) {
        const preview = names.slice(0, 2).join(", ") + (names.length > 2 ? ` +${names.length - 2}` : "");
        hints.push(headOf(preview, 54));
      } else {
        hints.push(`${k}: ${v.length} item${v.length === 1 ? "" : "s"}`);
      }
    } else if (v && typeof v === "object") {
      const sub = Object.entries(v as Record<string, unknown>)
        .filter(([, sv]) => typeof sv === "string" && sv.trim())
        .slice(0, 2)
        .map(([sk, sv]) => `${sk}: ${headOf(String(sv).trim(), 20)}`);
      if (sub.length) hints.push(sub.join(", "));
    }
    if (hints.length >= 2) break;
  }
  if (hints.length) return headOf(hints.join(" · "), 64);
  return `${entries.length} arg${entries.length === 1 ? "" : "s"}`;
}

/** Human-friendly duration label for completed steps ("420ms", "1.8s"). */
export function formatDuration(ms: number | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return "";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)}s`;
  const m = Math.floor(ms / 60_000);
  const s = Math.round((ms % 60_000) / 1000);
  return s ? `${m}m ${s}s` : `${m}m`;
}

const EFFORT_REASON: Record<string, string> = {
  verify_failed: "after verification check",
  recovery_error: "after an error",
  loop_nudge: "to break a repeat",
  invalid_twice: "after invalid tool call",
  outcome_retry: "double-checking result",
  read_others_text: "careful after outside text",
  step_up: "stepped up to stronger local model",
};

export function effortReasonLabel(reason: string | undefined): string {
  if (!reason) return "";
  return EFFORT_REASON[reason] ?? reason.replaceAll("_", " ");
}

export type ChatRow =
  | { kind: "activity"; items: ChatItem[]; key: string }
  | { kind: "one"; item: ChatItem; key: string };

const ACTIVITY_KINDS = new Set<ChatItem["kind"]>(["thought", "tool", "recall"]);

/** Group consecutive turn activity (thoughts, tool calls, commands, recalls) into one
 * collapsible dropdown row above the final reply. Also folds legacy intermediate `agent`
 * narration messages (no task_id/outcome/noticeSource) that directly precede a tool/recall. */
export function groupChatRows(chat: ChatItem[]): ChatRow[] {
  const out: ChatRow[] = [];
  for (let i = 0; i < chat.length; i++) {
    const item = chat[i];
    const key = `${item.time}:${i}`;
    let asActivity: ChatItem | null = null;
    if (ACTIVITY_KINDS.has(item.kind)) {
      asActivity = item;
    } else if (
      item.kind === "agent" &&
      !item.task_id &&
      !item.outcome &&
      !item.noticeSource
    ) {
      const next = chat[i + 1];
      const prev = out[out.length - 1];
      if (
        (next && ACTIVITY_KINDS.has(next.kind)) ||
        (prev?.kind === "activity" && next && (ACTIVITY_KINDS.has(next.kind) || next.kind === "agent"))
      ) {
        asActivity = { ...item, kind: "thought" };
      }
    }
    if (asActivity) {
      const last = out[out.length - 1];
      if (last?.kind === "activity") last.items.push(asActivity);
      else out.push({ kind: "activity", items: [asActivity], key });
    } else {
      out.push({ kind: "one", item, key });
    }
  }
  return out;
}
