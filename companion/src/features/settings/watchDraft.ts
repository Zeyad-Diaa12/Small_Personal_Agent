// What the automation form edits, and how it maps to the core's `watches.create` and
// `watches.update` (ADR-0060, ADR-0064). An update sends only what changed, so renaming an
// automation keeps its cursor and its approved Act routine. Compatible old definitions survive
// round trip untouched.
import type { WatchItem } from "../../core/types";

export type TimeMode = "every" | "daily" | "in" | "date";
export type WatchKind = "folder" | "page" | "time" | "mcp" | "spa";

export const SPA_EVENT_OPTIONS: ReadonlyArray<{ id: string; label: string }> = [
  { id: "task_unsure", label: "Task finished unsure" },
  { id: "task_stopped", label: "Task stopped" },
  { id: "task_failed", label: "Task failed" },
  { id: "task_waiting", label: "Task waiting for you" },
];

export const SPA_EVENT_IDS = new Set(SPA_EVENT_OPTIONS.map((e) => e.id));

/** Per-source check floors and defaults matching `watch_service.py`. */
export const KIND_FLOORS_S: Record<string, number> = {
  time: 30,
  folder: 60,
  page: 900,
  mcp: 300,
  spa: 30,
};

export const KIND_DEFAULTS_S: Record<string, number> = {
  time: 60,
  folder: 300,
  page: 3600,
  mcp: 900,
  spa: 60,
};

export interface WatchDraft {
  name: string;
  kind: string;
  /** Folder path, page address, MCP tool key or SPA event. */
  source: string;
  /** File pattern for folders, a keyword to look for on pages/MCP. */
  condition: string;
  instruction: string;
  mcpArgs: string;
  importance: Record<string, string>;
  keywords: string;
  grantMcpRead: boolean;
  timeMode: TimeMode;
  everyMinutes: number;
  inMinutes: number;
  dailyAt: string;
  days: string[];
  /** Local date and time, as a `datetime-local` input writes it. */
  dateAt: string;
  urgent: boolean;
  level: string;
  intervalS: number;
}

export type DraftField =
  | "name"
  | "source"
  | "everyMinutes"
  | "inMinutes"
  | "dailyAt"
  | "dateAt"
  | "mcpArgs"
  | "intervalS";

export interface DraftIssue {
  field: DraftField;
  message: string;
}

export interface EditImpact {
  display: boolean;
  timing: boolean;
  detection: boolean;
  permission: boolean;
  resetsAct: boolean;
  summary: string;
}

export type AutomationRowState =
  | "proposed"
  | "running"
  | "paused"
  | "held"
  | "completed"
  | "off";

export interface AutomationStatusInfo {
  state: AutomationRowState;
  badge: string;
  tone: "ok" | "warn" | "bad" | "muted";
  reason: string;
  recovery: "resume_all" | "resume" | "reschedule" | "edit" | "review" | "enable_global" | null;
  recoveryLabel: string;
}

type Fields = Record<string, unknown>;

const SOURCE_KEY: Record<string, string> = { folder: "path", page: "url", mcp: "tool", spa: "event" };
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;
const MIN_CHECK_S = 30;
const LEGACY_ALL_GLOBS = new Set(["*", "*.*"]);

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const asFields = (value: unknown): Fields =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Fields) : {};

function localInput(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}`;
}

export function normalizeFolderGlob(raw: string): string {
  const trimmed = raw.trim();
  return LEGACY_ALL_GLOBS.has(trimmed) ? "" : trimmed;
}

/** Check whether a URL is a public HTTPS address (rejects http, localhost and private IPs). */
export function validatePublicHttpsUrl(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "Enter a public HTTPS web address.";
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return "Enter a valid web address starting with https://.";
  }
  if (parsed.protocol !== "https:") {
    return "Web page automations only support public https:// addresses.";
  }
  const host = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (
    !host ||
    host === "localhost" ||
    host.endsWith(".localhost") ||
    host.endsWith(".local") ||
    host === "::1" ||
    /^127\./.test(host) ||
    /^10\./.test(host) ||
    /^192\.168\./.test(host) ||
    /^169\.254\./.test(host) ||
    /^172\.(1[6-9]|2\d|3[01])\./.test(host) ||
    /^0\./.test(host)
  ) {
    return "Use a public HTTPS website, not a local or private network address.";
  }
  return "";
}

export function emptyDraft(kind: WatchKind = "folder"): WatchDraft {
  return {
    name: "",
    kind,
    source: "",
    condition: "",
    instruction: "",
    mcpArgs: "",
    importance: {},
    keywords: "",
    grantMcpRead: false,
    timeMode: "every",
    everyMinutes: 30,
    inMinutes: 15,
    dailyAt: "09:00",
    days: [],
    dateAt: "",
    urgent: false,
    level: kind === "time" ? "suggest" : "notice",
    intervalS: KIND_DEFAULTS_S[kind] ?? 300,
  };
}

/** Clear incompatible source/filter/consent fields when the user switches automation kind. */
export function resetDraftForKind(current: WatchDraft, nextKind: string): WatchDraft {
  const fresh = emptyDraft(nextKind as WatchKind);
  return {
    ...fresh,
    name: current.name,
    instruction: current.instruction,
    level: nextKind === "time" ? "suggest" : current.level === "suggest" ? "suggest" : "notice",
  };
}

export function draftOf(watch: WatchItem): WatchDraft {
  const draft = emptyDraft((watch.kind as WatchKind) || "folder");
  const target = asFields(watch.target);
  const predicate = asFields(watch.predicate);
  draft.name = watch.name;
  draft.kind = watch.kind;
  draft.instruction = watch.instruction ?? "";
  draft.level = watch.level;
  draft.intervalS = watch.interval_s ?? KIND_DEFAULTS_S[watch.kind] ?? draft.intervalS;
  if (watch.kind === "time") {
    const at = text(target.once_at) || text(target.at);
    if (typeof target.every_s === "number") {
      draft.timeMode = "every";
      draft.everyMinutes = target.every_s / 60;
    } else if (typeof target.in_minutes === "number") {
      draft.timeMode = "in";
      draft.inMinutes = target.in_minutes;
    } else if (CLOCK.test(at)) {
      draft.timeMode = "daily";
      draft.dailyAt = at;
      draft.days = Array.isArray(target.days) ? target.days.map(String) : [];
    } else {
      draft.timeMode = "date";
      draft.dateAt = localInput(at);
    }
    draft.urgent = predicate.urgent === true;
    return draft;
  }
  draft.source = text(target[SOURCE_KEY[watch.kind]]);
  if (watch.kind === "folder") {
    draft.condition = normalizeFolderGlob(text(target.glob));
  } else if (watch.kind === "page" || watch.kind === "mcp") {
    draft.condition = text(predicate.contains);
  }
  if (watch.kind === "mcp") {
    draft.importance = Object.fromEntries(Object.entries(asFields(predicate.importance)).map(([k,v]) => [k, String(v)]));
    if (Array.isArray(predicate.match_any)) draft.keywords = predicate.match_any.join("\n");
    const rawArgs = target.arguments ?? target.args;
    if (rawArgs && typeof rawArgs === "object" && !Array.isArray(rawArgs) && Object.keys(rawArgs as Fields).length > 0) {
      draft.mcpArgs = JSON.stringify(rawArgs, null, 2);
    }
  }
  return draft;
}

function scheduleOf(d: WatchDraft): Fields {
  if (d.timeMode === "every") return { every_minutes: Number(d.everyMinutes) };
  if (d.timeMode === "in") return { in_minutes: Number(d.inMinutes) };
  if (d.timeMode === "daily") return { at: d.dailyAt, ...(d.days.length ? { days: d.days } : {}) };
  return { at: d.dateAt };
}

const scheduleChanged = (before: WatchDraft, d: WatchDraft): boolean =>
  JSON.stringify(scheduleOf(before)) !== JSON.stringify(scheduleOf(d));

const checkEvery = (d: WatchDraft): number => Math.max(MIN_CHECK_S, Math.round(Number(d.intervalS)) || 300);

function parseArgs(raw: string): Fields {
  if (!raw.trim()) return {};
  const parsed: unknown = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error('MCP arguments must be a JSON object, e.g. {"limit": 5}.');
  }
  return parsed as Fields;
}

/** Field-linked validation issue, or null when the draft can be saved. */
export function draftIssue(d: WatchDraft, before?: WatchDraft): DraftIssue | null {
  if (!d.name.trim()) return { field: "name", message: "Give this automation a name." };

  if (d.kind === "time") {
    if (d.timeMode === "every" && !(Number(d.everyMinutes) >= 1)) {
      return { field: "everyMinutes", message: "Repeat every 1 minute or more." };
    }
    if (d.timeMode === "in" && !(Number(d.inMinutes) >= 1)) {
      return { field: "inMinutes", message: "Use 1 minute or more." };
    }
    if (d.timeMode === "daily" && !CLOCK.test(d.dailyAt)) {
      return { field: "dailyAt", message: "Pick a time." };
    }
    if (d.timeMode === "date") {
      const at = new Date(d.dateAt).getTime();
      if (Number.isNaN(at)) return { field: "dateAt", message: "Pick a date and time." };
      if ((!before || scheduleChanged(before, d)) && at <= Date.now()) {
        return { field: "dateAt", message: "Pick a time that is still ahead." };
      }
    }
    return null;
  }

  if (!d.source.trim()) {
    const msg =
      d.kind === "folder"
        ? "Choose or enter a folder to watch."
        : d.kind === "page"
          ? "Enter a public HTTPS web address."
          : d.kind === "spa"
            ? "Choose an SPA event to watch."
            : "Choose a connected MCP tool.";
    return { field: "source", message: msg };
  }

  const sourceChanged = !before || d.source.trim() !== before.source.trim();
  if (d.kind === "page" && sourceChanged) {
    const urlErr = validatePublicHttpsUrl(d.source);
    if (urlErr) return { field: "source", message: urlErr };
  }
  if (d.kind === "spa" && sourceChanged && !SPA_EVENT_IDS.has(d.source.trim())) {
    return { field: "source", message: "Choose one of SPA's supported events." };
  }
  if (d.kind === "mcp" && d.mcpArgs.trim()) {
    try {
      parseArgs(d.mcpArgs);
    } catch (e) {
      return { field: "mcpArgs", message: String((e as Error).message || "Enter a valid JSON object.") };
    }
  }
  const floor = KIND_FLOORS_S[d.kind] ?? MIN_CHECK_S;
  const intervalChanged = !before || checkEvery(d) !== checkEvery(before);
  if (intervalChanged && (!Number.isFinite(Number(d.intervalS)) || Number(d.intervalS) < floor)) {
    return {
      field: "intervalS",
      message: `Minimum check interval for ${d.kind} automations is ${floor} seconds.`,
    };
  }
  return null;
}

/** Why the form cannot be saved yet, or "" when it can. `before` is set when editing. */
export function draftProblem(d: WatchDraft, before?: WatchDraft): string {
  return draftIssue(d, before)?.message ?? "";
}

function connectedFilters(d: WatchDraft): Fields {
  const importance = Object.fromEntries(Object.entries(d.importance)
    .filter(([, v]) => v.trim())
    .map(([k, v]) => [k, k === "mentioned" ? v === "true" : v.trim()]));
  const terms = d.keywords.split("\n").map(s => s.trim()).filter(Boolean);
  return {
    ...(Object.keys(importance).length ? {importance} : {}),
    ...(terms.length ? {match_any: terms} : {}),
  };
}

export function createParams(d: WatchDraft): Fields {
  const name = d.name.trim();
  const source = d.source.trim();
  const condition = d.kind === "folder" ? normalizeFolderGlob(d.condition) : d.condition.trim();
  let target: Fields;
  let predicate: Fields = {};
  if (d.kind === "time") {
    target = { ...scheduleOf(d), label: name };
    if (d.urgent) predicate = { urgent: true };
  } else if (d.kind === "folder") {
    target = condition ? { path: source, glob: condition } : { path: source };
    predicate = { on: "added" };
  } else if (d.kind === "spa") {
    target = { event: source };
  } else {
    target = d.kind === "mcp" ? { tool: source, arguments: parseArgs(d.mcpArgs) } : { url: source };
    if (condition) predicate = { contains: condition };
    if (d.kind === "mcp") Object.assign(predicate, connectedFilters(d));
  }
  return {
    name,
    kind: d.kind,
    target,
    predicate,
    instruction: d.instruction.trim() || undefined,
    level: d.level,
    ...(d.kind === "time" ? {} : { interval_s: checkEvery(d) }),
    ...(d.kind === "mcp" ? {status: "proposed"} : {}),
  };
}

/** Classify what an edit changes so the Review step can explain what stays vs resets. */
export function classifyEditImpact(watch: WatchItem, d: WatchDraft): EditImpact {
  const before = draftOf(watch);
  const display = d.name.trim() !== before.name.trim() || d.instruction.trim() !== before.instruction.trim();
  const timing =
    watch.kind === "time"
      ? scheduleChanged(before, d) || d.urgent !== before.urgent
      : checkEvery(d) !== checkEvery(before);
  const sourceChanged = watch.kind !== "time" && d.source.trim() !== before.source.trim();
  const conditionChanged =
    watch.kind === "folder"
      ? normalizeFolderGlob(d.condition) !== normalizeFolderGlob(before.condition)
      : (watch.kind === "page" || watch.kind === "mcp") && d.condition.trim() !== before.condition.trim();
  const detection = sourceChanged || conditionChanged || (d.kind === "mcp" &&
    JSON.stringify(connectedFilters(d)) !== JSON.stringify(connectedFilters(before)));
  const permission = d.level !== before.level || sourceChanged;
  const resetsAct = watch.level === "act" && (timing || detection || permission || d.instruction.trim() !== before.instruction.trim());

  let summary = "No changes yet.";
  if (resetsAct) {
    summary = "Changing schedule, source, filter or level turns Act off until you rehearse the routine again.";
  } else if (display && !timing && !detection && !permission) {
    summary =
      watch.level === "act"
        ? "Display-only change: keeps your cursor and approved Act routine."
        : "Display-only change: keeps your existing progress and cursor.";
  } else if (detection) {
    summary = "Detection scope changed: progress will reset for the new target or filter.";
  } else if (timing || permission) {
    summary = "Updates timing or delivery without changing what is watched.";
  }
  return { display, timing, detection, permission, resetsAct, summary };
}

/** The changed fields for `watches.update`, or null when nothing changed. */
export function updateParams(watch: WatchItem, d: WatchDraft): Fields | null {
  const before = draftOf(watch);
  const out: Fields = {};
  const oldTarget = asFields(watch.target);
  const oldPredicate = asFields(watch.predicate);
  const fired = watch.paused_reason === "completed";
  const name = d.name.trim();
  const renamed = name !== before.name;
  if (renamed) out.name = name;

  if (watch.kind === "time") {
    if (scheduleChanged(before, d)) {
      out.target = { ...scheduleOf(d), label: name };
      if (fired) out.enabled = true; // a new time sets a finished reminder again
    } else if (renamed && !fired) {
      out.target = { ...oldTarget, label: name };
    }
    if (d.urgent !== before.urgent) out.predicate = { ...oldPredicate, urgent: d.urgent };
  } else {
    const source = d.source.trim();
    const condition = watch.kind === "folder" ? normalizeFolderGlob(d.condition) : d.condition.trim();
    const sourceChanged = source !== before.source;
    const conditionChanged = condition !== before.condition;
    if (watch.kind === "folder") {
      if (sourceChanged || conditionChanged) {
        const { glob: _old, ...rest } = oldTarget;
        out.target = { ...rest, path: source, ...(condition ? { glob: condition } : {}) };
      }
    } else if (watch.kind === "page") {
      if (sourceChanged) out.target = { ...oldTarget, url: source };
      if (conditionChanged) {
        const { contains: _old, ...rest } = oldPredicate;
        out.predicate = condition ? { ...rest, contains: condition } : rest;
      }
    } else if (watch.kind === "mcp") {
      const filters = connectedFilters(d);
      if (conditionChanged || JSON.stringify(filters) !== JSON.stringify(connectedFilters(before))) {
        const { contains: _old, importance: _rules, match_any: _terms, ...rest } = oldPredicate;
        out.predicate = { ...rest, ...filters, ...(condition ? {contains: condition} : {}) };
      }
    }
    if (checkEvery(d) !== checkEvery(before)) out.interval_s = checkEvery(d);
  }

  if (d.instruction.trim() !== before.instruction.trim()) out.instruction = d.instruction.trim();
  if (d.level !== before.level) out.level = d.level;
  if (!Object.keys(out).length) return null;
  return { watch_id: watch.id, ...(watch.revision === undefined ? {} : { revision: watch.revision }),
    ...(watch.version === undefined ? {} : { expected_version: watch.version }), ...out };
}

/** Honest status, reason and recovery action for an automation row. */
export function describeAutomationStatus(
  w: WatchItem,
  opts: { globalPaused: boolean; proactivity: string },
): AutomationStatusInfo {
  if (w.status === "proposed" || w.proposed) {
    return {
      state: "proposed",
      badge: "Needs review",
      tone: "warn",
      reason: "Waiting for your approval before it starts.",
      recovery: "review",
      recoveryLabel: "Review",
    };
  }
  if (w.paused_reason === "completed") {
    return {
      state: "completed",
      badge: "Completed",
      tone: "muted",
      reason: "This one-time reminder already ran.",
      recovery: "reschedule",
      recoveryLabel: "Reschedule",
    };
  }
  if (w.paused_reason) {
    const raw = w.paused_reason.toLowerCase();
    if (raw === "kill_switch") {
      return {
        state: "held",
        badge: "Held · Stop all",
        tone: "bad",
        reason: "Held when Stop all was pressed. Resume all automations when you're ready.",
        recovery: "resume_all",
        recoveryLabel: "Resume all",
      };
    }
    if (raw.includes("grant") || raw.includes("revoked")) {
      return {
        state: "held",
        badge: "Held · Access revoked",
        tone: "bad",
        reason: "Its background read permission was revoked or changed.",
        recovery: "edit",
        recoveryLabel: "Edit",
      };
    }
    if (raw.includes("folder") || raw.includes("path") || raw.includes("root")) {
      return {
        state: "held",
        badge: "Held · Folder access",
        tone: "bad",
        reason: "The watched folder is no longer accessible inside allowed folders.",
        recovery: "edit",
        recoveryLabel: "Update folder",
      };
    }
    if (raw.includes("noisy") || raw.includes("rate")) {
      return {
        state: "held",
        badge: "Held · Too noisy",
        tone: "warn",
        reason: "Paused automatically because it triggered repeatedly. Narrow the filter or resume.",
        recovery: "resume",
        recoveryLabel: "Resume",
      };
    }
    return {
      state: "held",
      badge: "Held",
      tone: "warn",
      reason: `Held automatically (${w.paused_reason.replaceAll("_", " ")}).`,
      recovery: "resume",
      recoveryLabel: "Resume",
    };
  }
  if (opts.proactivity === "off") {
    return {
      state: "off",
      badge: "Off (global)",
      tone: "muted",
      reason: "Global automation mode is set to Off.",
      recovery: "enable_global",
      recoveryLabel: "Set to Notice",
    };
  }
  if (opts.globalPaused) {
    return {
      state: "paused",
      badge: "Paused (all)",
      tone: "muted",
      reason: "All automations are currently paused.",
      recovery: "resume_all",
      recoveryLabel: "Resume all",
    };
  }
  if (!w.enabled || w.status === "paused") {
    return {
      state: "paused",
      badge: "Paused",
      tone: "muted",
      reason: "Turn the switch on when you want it running again.",
      recovery: null,
      recoveryLabel: "",
    };
  }
  const levelLabel =
    w.level === "act" ? "Act" : w.level === "suggest" ? "Suggest" : "Notice";
  return {
    state: "running",
    badge: `Running · ${levelLabel}`,
    tone: "ok",
    reason: "",
    recovery: null,
    recoveryLabel: "",
  };
}
