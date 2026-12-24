// Pure helpers for Activity log formatting and retention settings (ADR-0073).
// Kept free of Svelte runtime imports so both ActivityPage and Node unit tests can import it.

export interface LogDayOption {
  value: number;
  label: string;
}

export const LOG_DAY_OPTIONS: LogDayOption[] = [
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
  { value: 90, label: "90 days" },
  { value: 0, label: "No limit" },
];

const NUMBER_FMT = new Intl.NumberFormat("en-US");

/** Only show retention controls when the connected core provides `settings.log_days`. */
export function hasLogDays(s: any): boolean {
  return typeof s?.log_days === "number" && Number.isFinite(s.log_days);
}

/** Human-readable size for redacted result/argument payloads. */
export function formatCharCount(chars: number): string {
  const n = Math.max(0, Math.round(chars));
  return `${NUMBER_FMT.format(n)} ${n === 1 ? "character" : "characters"}`;
}

/** Detect `{ chars, hash }` placeholders written by the core instead of long text. */
export function isHashedValue(v: unknown): v is { chars: number; hash: string } {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return false;
  const o = v as Record<string, unknown>;
  return typeof o.chars === "number" && Number.isFinite(o.chars) && typeof o.hash === "string";
}

function replaceHashedValues(v: unknown): unknown {
  if (isHashedValue(v)) return formatCharCount(v.chars);
  if (Array.isArray(v)) return v.map(replaceHashedValues);
  if (typeof v === "object" && v !== null) {
    const out: Record<string, unknown> = {};
    for (const [k, val] of Object.entries(v)) out[k] = replaceHashedValues(val);
    return out;
  }
  return v;
}

export function formatArgValue(v: unknown): string {
  if (isHashedValue(v)) return formatCharCount(v.chars);
  if (typeof v === "string") return v.length > 120 ? `${v.slice(0, 120)}…` : v;
  if (v === null || v === undefined) return String(v);
  if (typeof v === "object") {
    const text = JSON.stringify(replaceHashedValues(v));
    return text.length > 140 ? `${text.slice(0, 140)}…` : text;
  }
  return String(v);
}

export interface ArgSummaryRow {
  key: string;
  value: string;
  title?: string;
}

export function argSummaryRows(args: unknown): ArgSummaryRow[] {
  if (typeof args !== "object" || args === null || Array.isArray(args)) return [];
  return Object.entries(args as Record<string, unknown>).map(([key, v]) => {
    if (isHashedValue(v)) {
      return { key, value: formatCharCount(v.chars), title: `Hash: ${v.hash}` };
    }
    return { key, value: formatArgValue(v) };
  });
}

/** What the log kept of a task's answer: the start of a short one, the size of a long one. */
export function answerSummary(answer: unknown): string {
  if (isHashedValue(answer)) return `Answer of ${formatCharCount(answer.chars)}`;
  return typeof answer === "string" ? answer.slice(0, 300) : "";
}

/** What an entry says in words of its own, below its kind. */
export function entryNote(entry: Record<string, unknown>): string {
  if (entry.kind === "task_completed") return answerSummary(entry.answer);
  if (entry.kind !== "cleanup_failed") return "";
  const where = entry.part === "chats" ? "saved chats" : "older activity";
  return `SPA could not finish hiding keys in ${where}. It tries again within a day, or when SPA starts.`;
}

export interface ResultSummary {
  text?: string;
  size?: string;
  hash?: string;
}

export function resultSummary(e: any): ResultSummary | null {
  if (typeof e?.result === "string" && e.result.length > 0) {
    return { text: e.result.slice(0, 200) };
  }
  if (typeof e?.result_chars === "number" && Number.isFinite(e.result_chars)) {
    const out: ResultSummary = { size: formatCharCount(e.result_chars) };
    if (typeof e.result_hash === "string" && e.result_hash.trim()) {
      out.hash = e.result_hash.trim();
    }
    return out;
  }
  return null;
}

export interface ErrorSummary {
  category?: string;
  text?: string;
}

export function errorSummary(e: any): ErrorSummary | null {
  const category =
    typeof e?.error_category === "string" && e.error_category.trim()
      ? e.error_category.trim()
      : undefined;
  const text =
    typeof e?.error === "string" && e.error.trim()
      ? e.error.trim().slice(0, 240)
      : undefined;
  if (!category && !text) return null;
  if (category && text && category.toLowerCase() === text.toLowerCase()) {
    return { category };
  }
  return { ...(category ? { category } : {}), ...(text ? { text } : {}) };
}

/** What SPA saw a press send (`tool_result.sent`), in plain words. */
export function formatSent(sent: unknown): string | null {
  if (typeof sent !== "string" || !sent.trim()) return null;
  switch (sent.trim().toLowerCase()) {
    case "submitted":
      return "A form was sent";
    case "requested": // it left, but SPA cannot say that it was taken
    case "pressed":
    default:
      return "Something may have been sent";
  }
}

export function kindTone(k: string): "" | "bad" | "ask" | "ok" {
  if (/fail|error|blocked|kill|invalid/.test(k)) return "bad";
  if (/approval|check/.test(k)) return "ask";
  if (/completed|result/.test(k)) return "ok";
  return "";
}

export function entryTone(e: any): "" | "bad" | "ask" | "ok" {
  if (e?.kind === "tool_result" && (e.ok === false || e.error || e.error_category)) return "bad";
  return kindTone(typeof e?.kind === "string" ? e.kind : "");
}
