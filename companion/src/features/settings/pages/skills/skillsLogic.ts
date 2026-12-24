// Pure helpers and shared types for the Skills settings page (ADR-0032, ADR-0048, ADR-0079).
// Kept free of Svelte runtime imports so Node unit tests can import them directly.

export type SkillNotListed = "" | "off" | "too_many" | "not_trusted";
export type SkillFilter = "all" | "on" | "unchecked";

export interface SkillItem {
  name: string;
  description: string;
  source: string;
  files: string[];
  scripts: string[];
  size: number;
  body_chars: number;
  triggers: string[];
  compatibility: string;
  allowed_tools: string[];
  unknown_tools: string[];
  digest: string;
  enabled: boolean;
  trusted: boolean;
  listed: boolean;
  not_listed: SkillNotListed;
}

export interface SkillDetail extends SkillItem {
  text: string;
}

export interface SkillDraft {
  id: string;
  kind: "new" | "patch";
  name: string;
  description: string;
  reason: string;
  text: string;
  diff?: string;
  tainted: boolean;
  warnings?: string[];
  created: string;
}

export interface SkillStat {
  skill_name: string;
  uses: number;
  successes: number;
  failures: number;
  recent_failures: number;
  needs_review: boolean;
  last_error: string;
}

export interface SkillStatusInfo {
  label: string;
  detail: string;
  tone: "" | "ok" | "warn";
}

export interface SanitizedText {
  text: string;
  hiddenCount: number;
}

export interface SortedSkillFile {
  name: string;
  script: boolean;
}

export const SEARCH_THRESHOLD = 8;
export const BODY_CAP = 12000;
export const DIGEST_REFUSED_TEXT = "The skill's files changed since you looked at them. Look again.";

// All control, format (incl. soft hyphen, bidi marks, BOM, tags U+E0000-U+E0FFF),
// line/paragraph separators, private use, lone surrogates, default-ignorable code points,
// and Braille Pattern Blank (U+2800). Normal Arabic letters stay untouched.
const HIDDEN_CHAR_RE =
  /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Co}\p{Cs}\p{Default_Ignorable_Code_Point}\u2800]/u;
const EXT_PICT_RE = /\p{Extended_Pictographic}/u;
const KEYCAP_BASE_RE = /[0-9#*]/;

export function isImportedSkill(skill: Pick<SkillItem, "name" | "source">, trustMarks: Record<string, string>): boolean {
  return skill.source === "imported" || Object.prototype.hasOwnProperty.call(trustMarks, skill.name);
}

export function isTrustedSkill(
  skill: Pick<SkillItem, "name" | "source" | "digest" | "trusted">,
  trustMarks: Record<string, string>,
): boolean {
  if (!isImportedSkill(skill, trustMarks)) return true;
  return Boolean(skill.digest) && skill.trusted;
}

export function hasChangedSinceTrusted(
  skill: Pick<SkillItem, "name" | "digest">,
  trustMarks: Record<string, string>,
): boolean {
  if (!Object.prototype.hasOwnProperty.call(trustMarks, skill.name)) return false;
  const mark = trustMarks[skill.name] ?? "";
  return Boolean(mark && mark !== skill.digest);
}

export function isUnreadableDigest(skill: Pick<SkillItem, "digest">): boolean {
  return !skill.digest;
}

export function canTrustSkill(skill: Pick<SkillItem, "digest">): boolean {
  return Boolean(skill.digest);
}

export function skillTrustLabel(
  skill: Pick<SkillItem, "name" | "source" | "digest" | "trusted">,
  trustMarks: Record<string, string>,
): string {
  if (!isImportedSkill(skill, trustMarks)) return "";
  if (hasChangedSinceTrusted(skill, trustMarks)) return "Changed since you trusted it";
  if (isTrustedSkill(skill, trustMarks)) return "Trusted";
  return "Imported, not checked yet";
}

export function skillStatusInfo(
  skill: Pick<SkillItem, "name" | "source" | "digest" | "trusted" | "not_listed">,
  trustMarks: Record<string, string>,
): SkillStatusInfo {
  if (skill.not_listed === "off") {
    return {
      label: "Off",
      detail: "Turned off. Turn it on to let SPA use it.",
      tone: "",
    };
  }
  if (skill.not_listed === "too_many") {
    return {
      label: "Too many skills are on",
      detail: `Too many skills are on, so the model doesn't see this one in its list. SPA still suggests it when a message fits, and /${skill.name} works.`,
      tone: "warn",
    };
  }
  if (skill.not_listed === "not_trusted") {
    if (hasChangedSinceTrusted(skill, trustMarks)) {
      return {
        label: "Changed since you trusted it",
        detail:
          "Changed since you trusted it: the model sees only its name. If it loads this skill, SPA treats the text like a web page and asks more often in that chat.",
        tone: "warn",
      };
    }
    return {
      label: "Imported, not checked yet",
      detail:
        "Imported, not checked yet: the model sees only its name. If it loads this skill, SPA treats the text like a web page and asks more often in that chat.",
      tone: "warn",
    };
  }
  return {
    label: "In list",
    detail: "The model sees this skill in its list.",
    tone: "ok",
  };
}

export function countUncheckedImported(
  skills: readonly Pick<SkillItem, "name" | "source" | "digest" | "trusted">[],
  trustMarks: Record<string, string>,
): number {
  let count = 0;
  for (const s of skills) {
    if (isImportedSkill(s, trustMarks) && !isTrustedSkill(s, trustMarks)) count += 1;
  }
  return count;
}

export function uncheckedBannerText(count: number): string {
  if (count <= 0) return "";
  return count === 1
    ? "1 imported skill is not checked yet."
    : `${count} imported skills are not checked yet.`;
}

function hexCode(codePoint: number): string {
  return `U+${codePoint.toString(16).toUpperCase().padStart(4, "0")}`;
}

function formatHiddenRun(firstCodePoint: number, count: number): string {
  const first = hexCode(firstCodePoint);
  if (count === 1) return `[${first}]`;
  const extra = count - 1;
  return `[${first} and ${extra} more hidden ${extra === 1 ? "character" : "characters"}]`;
}

function isHiddenCodePoint(
  cps: readonly string[],
  i: number,
  showWhitespaceControls: boolean,
): boolean {
  const ch = cps[i];
  const cp = ch.codePointAt(0)!;
  if (!showWhitespaceControls && (cp === 0x0a || cp === 0x09)) return false;
  if (!HIDDEN_CHAR_RE.test(ch)) return false;
  // Keep emoji/keycap variation selectors (U+FE0E, U+FE0F) right after an emoji or keycap base.
  if ((cp === 0xfe0e || cp === 0xfe0f) && i > 0) {
    const prev = cps[i - 1];
    if (EXT_PICT_RE.test(prev) || KEYCAP_BASE_RE.test(prev)) return false;
  }
  // Keep ZWJ (U+200D) between two emojis (skipping an optional variation selector before ZWJ).
  if (cp === 0x200d && i > 0 && i + 1 < cps.length) {
    let prevIdx = i - 1;
    if (prevIdx > 0) {
      const prevCp = cps[prevIdx].codePointAt(0)!;
      if (prevCp === 0xfe0e || prevCp === 0xfe0f) prevIdx -= 1;
    }
    if (EXT_PICT_RE.test(cps[prevIdx]) && EXT_PICT_RE.test(cps[i + 1])) return false;
  }
  return true;
}

/** Make invisible, control, private-use, surrogate, and bidi/tag characters visible so untrusted
 * skill text cannot hide instructions or spoof layout. Consecutive hidden chars collapse into one mark. */
export function sanitizeUntrustedText(
  raw: string,
  options: { showWhitespaceControls?: boolean } = {},
): SanitizedText {
  const showWs = Boolean(options.showWhitespaceControls);
  const input = showWs ? (raw ?? "") : (raw ?? "").replace(/\r\n?/g, "\n");
  const cps = Array.from(input);
  let out = "";
  let hiddenCount = 0;
  let runStart: number | null = null;
  let runLen = 0;

  const flushRun = (): void => {
    if (runStart !== null) {
      out += formatHiddenRun(runStart, runLen);
      runStart = null;
      runLen = 0;
    }
  };

  for (let i = 0; i < cps.length; i++) {
    if (isHiddenCodePoint(cps, i, showWs)) {
      hiddenCount += 1;
      if (runStart === null) runStart = cps[i].codePointAt(0)!;
      runLen += 1;
    } else {
      flushRun();
      out += cps[i];
    }
  }
  flushRun();
  return { text: out, hiddenCount };
}

/** Show file names faithfully: reveal hidden/control characters (including CR/LF/tab) without
 * collapsing multiple spaces, trimming edge spaces, or clipping. */
export function sanitizeFileName(raw: string): string {
  return sanitizeUntrustedText(raw ?? "", { showWhitespaceControls: true }).text;
}

/** Collapse an untrusted label/name/description to one plain line and optionally clip it. */
export function sanitizeSingleLine(raw: string, maxChars?: number): string {
  const cleaned = sanitizeUntrustedText(raw ?? "")
    .text.replace(/[\n\t]+/g, " ")
    .replace(/ {2,}/g, " ")
    .trim();
  if (maxChars !== undefined && maxChars > 1 && cleaned.length > maxChars) {
    return `${cleaned.slice(0, maxChars - 1).trimEnd()}…`;
  }
  return cleaned;
}

export function countTextStats(raw: string): { chars: number; lines: number } {
  const normalized = (raw ?? "").replace(/\r\n?/g, "\n");
  if (!normalized) return { chars: 0, lines: 0 };
  const lines = normalized.endsWith("\n")
    ? normalized.split("\n").length - 1
    : normalized.split("\n").length;
  return { chars: normalized.length, lines };
}

export function sortSkillFiles(files: readonly string[], scripts: readonly string[]): SortedSkillFile[] {
  const scriptSet = new Set(scripts);
  return [...files]
    .map((name) => ({ name, script: scriptSet.has(name) }))
    .sort((a, b) => {
      if (a.script !== b.script) return a.script ? -1 : 1;
      return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
    });
}

export function shouldShowSkillSearch(totalCount: number): boolean {
  return totalCount >= SEARCH_THRESHOLD;
}

export function filterSkills(
  skills: readonly SkillItem[],
  query: string,
  filter: SkillFilter,
  trustMarks: Record<string, string>,
): SkillItem[] {
  const q = query.trim().toLowerCase();
  return skills.filter((s) => {
    if (filter === "on" && !s.enabled) return false;
    if (filter === "unchecked" && (!isImportedSkill(s, trustMarks) || isTrustedSkill(s, trustMarks))) {
      return false;
    }
    if (!q) return true;
    if (s.name.toLowerCase().includes(q)) return true;
    if (s.description.toLowerCase().includes(q)) return true;
    return s.triggers.some((t) => t.toLowerCase().includes(q));
  });
}

/** Keep history counts only for skills that are currently listed and have saved versions. */
export function pickSkillHistories(
  histories: Record<string, number> | null | undefined,
  skills: readonly Pick<SkillItem, "name">[],
): Record<string, number> {
  if (!histories) return {};
  const out: Record<string, number> = {};
  for (const s of skills) {
    const count = histories[s.name];
    if (typeof count === "number" && count > 0) out[s.name] = count;
  }
  return out;
}

export function skillFolderPath(dataDir: string | null | undefined, name: string): string {
  const base = (dataDir ?? "").trim().replace(/[\\/]+$/, "");
  if (!base || !name) return "";
  const sep = base.includes("\\") ? "\\" : "/";
  return `${base}${sep}skills${sep}${name}`;
}

export function isDigestRefusedError(message: string): boolean {
  const m = (message ?? "").toLowerCase();
  return m.includes("changed since you looked") || m === DIGEST_REFUSED_TEXT.toLowerCase();
}

export function hasExtraMetadata(
  skill: Pick<SkillItem, "triggers" | "compatibility" | "allowed_tools">,
): boolean {
  return Boolean(
    skill.triggers.length > 0 ||
      skill.compatibility.trim().length > 0 ||
      skill.allowed_tools.length > 0,
  );
}

export function formatBytes(n: number): string {
  return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`;
}

export function normalizeTrustMarks(raw: unknown): Record<string, string> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof v === "string") out[k] = v;
  }
  return out;
}

export type ReloadScope = "skills" | "learning";

export interface OptimisticToggleResult {
  enabled: boolean;
  listed: boolean;
  not_listed: SkillNotListed;
}

/** Immediate visual state after flipping a skill switch, before the core replies. */
export function applyOptimisticToggle(
  skill: Pick<SkillItem, "name" | "source" | "digest" | "trusted">,
  on: boolean,
  trustMarks: Record<string, string>,
): OptimisticToggleResult {
  if (!on) return { enabled: false, listed: false, not_listed: "off" };
  if (!isTrustedSkill(skill, trustMarks)) {
    return { enabled: true, listed: false, not_listed: "not_trusted" };
  }
  return { enabled: true, listed: true, not_listed: "" };
}

export interface ReloadSchedulerOptions {
  debounceMs?: number;
  maxWaitMs?: number;
  minIntervalMs?: number;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export interface ReloadScheduler {
  schedule: (...scopes: ReloadScope[]) => void;
  flush: (...scopes: ReloadScope[]) => Promise<void>;
  cancel: () => void;
}

/** Group scoped reload events so bursts coalesce into one run per scope batch,
 * firing 500 ms after the last event, at most 2 s after the first (or after
 * minIntervalMs while sustained clicks continue), and never dropping a scope. */
export function createReloadScheduler(
  run: (scopes: Set<ReloadScope>) => Promise<void>,
  options: ReloadSchedulerOptions = {},
): ReloadScheduler {
  const debounceMs = options.debounceMs ?? 500;
  const maxWaitMs = options.maxWaitMs ?? 2000;
  const minIntervalMs = options.minIntervalMs ?? 2000;
  const now = options.now ?? (() => Date.now());
  const setTimer = options.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = options.clearTimer ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>));

  const pending = new Set<ReloadScope>();
  let timer: unknown = null;
  let firstPendingAt: number | null = null;
  let lastRunAt = -Infinity;
  let active: Promise<void> | null = null;
  let cancelled = false;

  const stopTimer = (): void => {
    if (timer !== null) {
      clearTimer(timer);
      timer = null;
    }
  };

  const arm = (): void => {
    stopTimer();
    if (cancelled || active || pending.size === 0) return;
    const t = now();
    if (firstPendingAt === null) firstPendingAt = t;
    const debounceDue = t + debounceMs;
    const maxDue = firstPendingAt + maxWaitMs;
    const baseDue = Math.min(debounceDue, maxDue);
    const cooldownDue = lastRunAt === -Infinity ? baseDue : lastRunAt + minIntervalMs;
    const delay = Math.max(0, Math.max(baseDue, cooldownDue) - t);
    timer = setTimer(() => {
      timer = null;
      void execute();
    }, delay);
  };

  const execute = async (): Promise<void> => {
    if (cancelled || active || pending.size === 0) return;
    const batch = new Set(pending);
    pending.clear();
    firstPendingAt = null;
    lastRunAt = now();
    const job = (async () => {
      try {
        await run(batch);
      } catch {
        // Callers handle errors inside `run`; keep future reloads working.
      } finally {
        active = null;
        if (!cancelled && pending.size > 0) arm();
      }
    })();
    active = job;
    await job;
  };

  return {
    schedule(...scopes: ReloadScope[]): void {
      cancelled = false;
      for (const s of scopes) pending.add(s);
      if (pending.size === 0) return;
      if (active) return;
      arm();
    },
    async flush(...scopes: ReloadScope[]): Promise<void> {
      cancelled = false;
      for (const s of scopes) pending.add(s);
      stopTimer();
      if (active) {
        await active;
      }
      if (!cancelled && pending.size > 0) {
        await execute();
      }
    },
    cancel(): void {
      cancelled = true;
      stopTimer();
      pending.clear();
      firstPendingAt = null;
    },
  };
}
