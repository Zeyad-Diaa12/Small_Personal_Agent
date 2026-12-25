// Pure helpers for the Agent profile settings panel (ADR-0077).
// Kept free of Svelte imports so Node unit tests can import them directly.

import type { WebProfileSnapshot } from "../../core/types";

export const MAX_ANSWERS = 20;
export const MAX_CHARS = 200;
export const CONFLICT_MESSAGE = "The profile was changed in another window. Open it again first.";

export type DetailKey =
  | "full_name"
  | "given_name"
  | "family_name"
  | "email"
  | "phone"
  | "company"
  | "job_title"
  | "street"
  | "street2"
  | "city"
  | "region"
  | "postcode"
  | "country"
  | "birthday"
  | "website";

export type DetailGroup = "contact" | "address" | "other";

export interface DetailFieldDef {
  key: DetailKey;
  label: string;
  group: DetailGroup;
  inputType: "text" | "email" | "tel" | "date" | "url";
  placeholder: string;
  autocomplete: string;
  dir?: "ltr" | "auto";
}

export const DETAIL_FIELDS: readonly DetailFieldDef[] = [
  { key: "full_name", label: "Full name", group: "contact", inputType: "text", placeholder: "Alex Doe", autocomplete: "name" },
  { key: "given_name", label: "First name", group: "contact", inputType: "text", placeholder: "Alex", autocomplete: "given-name" },
  { key: "family_name", label: "Last name", group: "contact", inputType: "text", placeholder: "Doe", autocomplete: "family-name" },
  { key: "email", label: "Email", group: "contact", inputType: "email", placeholder: "alex@example.org", autocomplete: "email", dir: "ltr" },
  { key: "phone", label: "Phone", group: "contact", inputType: "tel", placeholder: "+1 555 010 0000", autocomplete: "tel", dir: "ltr" },
  { key: "company", label: "Company", group: "contact", inputType: "text", placeholder: "Example Corp", autocomplete: "organization" },
  { key: "job_title", label: "Job title", group: "contact", inputType: "text", placeholder: "Designer", autocomplete: "organization-title" },
  { key: "street", label: "Street", group: "address", inputType: "text", placeholder: "12 Oak Street", autocomplete: "address-line1" },
  { key: "street2", label: "Address line 2", group: "address", inputType: "text", placeholder: "Apt 4B", autocomplete: "address-line2" },
  { key: "city", label: "City", group: "address", inputType: "text", placeholder: "Portland", autocomplete: "address-level2" },
  { key: "region", label: "Region", group: "address", inputType: "text", placeholder: "Oregon", autocomplete: "address-level1" },
  { key: "postcode", label: "Postcode", group: "address", inputType: "text", placeholder: "97201", autocomplete: "postal-code", dir: "ltr" },
  { key: "country", label: "Country", group: "address", inputType: "text", placeholder: "United States", autocomplete: "country-name" },
  { key: "birthday", label: "Birthday", group: "other", inputType: "date", placeholder: "1990-05-14", autocomplete: "bday", dir: "ltr" },
  { key: "website", label: "Website", group: "other", inputType: "url", placeholder: "https://example.org", autocomplete: "url", dir: "ltr" },
];

export const DETAIL_LABELS: Record<DetailKey, string> = Object.fromEntries(
  DETAIL_FIELDS.map((f) => [f.key, f.label]),
) as Record<DetailKey, string>;

export interface AnswerRow {
  id: number;
  label: string;
  value: string;
}

export interface ProfileDraft {
  details: Record<DetailKey, string>;
  answers: AnswerRow[];
}

export interface CachedDraft {
  draft: ProfileDraft;
  saved: ProfileDraft;
  revision: string;
  nextRowId: number;
  showSeparateNames: boolean;
}

// In-memory only: keeps unsaved edits when switching Settings tabs. Never written to disk or localStorage.
let stashedDraft: CachedDraft | null = null;

export function stashDraft(entry: CachedDraft): void {
  stashedDraft = {
    draft: cloneDraft(entry.draft),
    saved: cloneDraft(entry.saved),
    revision: entry.revision,
    nextRowId: entry.nextRowId,
    showSeparateNames: entry.showSeparateNames,
  };
}

export function takeStashedDraft(): CachedDraft | null {
  if (!stashedDraft) return null;
  const copy: CachedDraft = {
    draft: cloneDraft(stashedDraft.draft),
    saved: cloneDraft(stashedDraft.saved),
    revision: stashedDraft.revision,
    nextRowId: stashedDraft.nextRowId,
    showSeparateNames: stashedDraft.showSeparateNames,
  };
  return copy;
}

export function clearStashedDraft(): void {
  stashedDraft = null;
}

export function emptyDetails(): Record<DetailKey, string> {
  return Object.fromEntries(DETAIL_FIELDS.map((f) => [f.key, ""])) as Record<DetailKey, string>;
}

export function emptyDraft(): ProfileDraft {
  return { details: emptyDetails(), answers: [] };
}

/** Produce a plain deep copy of a ProfileDraft (safe for Svelte `$state.snapshot` inputs). */
export function cloneDraft(source: ProfileDraft): ProfileDraft {
  const details = emptyDetails();
  for (const def of DETAIL_FIELDS) {
    details[def.key] = String(source.details?.[def.key] ?? "");
  }
  const answers: AnswerRow[] = (source.answers ?? []).map((r) => ({
    id: r.id,
    label: String(r.label ?? ""),
    value: String(r.value ?? ""),
  }));
  return { details, answers };
}

/** Convert a server snapshot into an editable draft with stable row ids. */
export function fromServerProfile(snapshot: WebProfileSnapshot): ProfileDraft {
  const details = emptyDetails();
  for (const def of DETAIL_FIELDS) {
    const val = snapshot.details?.[def.key];
    details[def.key] = typeof val === "string" ? val : "";
  }
  const answers: AnswerRow[] = Object.entries(snapshot.answers ?? {}).map(([label, value], i) => ({
    id: i + 1,
    label,
    value: typeof value === "string" ? value : "",
  }));
  return { details, answers };
}

/** Mirror the core's rule: split full_name only when it has exactly two words. */
export function splitNamePreview(fullName: string): { given_name: string; family_name: string } | null {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length !== 2) return null;
  return { given_name: parts[0], family_name: parts[1] };
}

/** Show First/Last name fields when full_name isn't two words or the user filled either one. */
export function needsSeparateNameFields(draft: ProfileDraft): boolean {
  if (draft.details.given_name.trim() || draft.details.family_name.trim()) return true;
  const full = draft.details.full_name.trim();
  if (!full) return false;
  return splitNamePreview(full) === null;
}

function normalizedAnswers(rows: AnswerRow[]): [string, string][] {
  return rows
    .map((r) => [r.label.trim(), r.value.trim()] as [string, string])
    .filter(([label, value]) => Boolean(label || value));
}

export function isDraftDirty(draft: ProfileDraft, saved: ProfileDraft): boolean {
  for (const def of DETAIL_FIELDS) {
    if (draft.details[def.key].trim() !== saved.details[def.key].trim()) return true;
  }
  const a = normalizedAnswers(draft.answers);
  const b = normalizedAnswers(saved.answers);
  if (a.length !== b.length) return true;
  for (let i = 0; i < a.length; i++) {
    if (a[i][0] !== b[i][0] || a[i][1] !== b[i][1]) return true;
  }
  return false;
}

export interface PreparedSave {
  details: Record<string, string>;
  answers: Record<string, string>;
  /** Row id at each 1-based position in `Object.keys(answers)` as serialized and sent. */
  sentAnswerRowIds: number[];
  fieldErrors: Partial<Record<DetailKey, string>>;
  answerErrors: Record<number, string>;
  formError: string;
}

/** Build the full save payload expected by `web_profile.save` and catch issues a JSON object cannot hold. */
export function prepareSavePayload(draft: ProfileDraft): PreparedSave {
  const details: Record<string, string> = {};
  const fieldErrors: Partial<Record<DetailKey, string>> = {};
  for (const def of DETAIL_FIELDS) {
    const value = draft.details[def.key].trim();
    if (!value) continue;
    if (value.length > MAX_CHARS) {
      fieldErrors[def.key] = `${def.label} is longer than ${MAX_CHARS} characters.`;
    }
    details[def.key] = value;
  }

  const entries: [string, string][] = [];
  const rowIdByLabel = new Map<string, number>();
  const answerErrors: Record<number, string> = {};
  const seen = new Set<string>();
  let formError = "";

  for (const row of draft.answers) {
    const label = row.label.trim();
    const value = row.value.trim();
    if (!label && !value) continue;
    if (!label && value) {
      answerErrors[row.id] = "Add a label or remove this row.";
      continue;
    }
    if (label && !value) {
      answerErrors[row.id] = "Add an answer or remove this row.";
      continue;
    }
    if (label.length > MAX_CHARS || value.length > MAX_CHARS) {
      answerErrors[row.id] = `Keep labels and answers under ${MAX_CHARS} characters.`;
    } else if (seen.has(label)) {
      answerErrors[row.id] = "Another answer already uses this label.";
    } else {
      seen.add(label);
      rowIdByLabel.set(label, row.id);
      entries.push([label, value]);
    }
  }

  // Object.fromEntries defines `__proto__` as a normal own data property instead of mutating prototype.
  const answers = Object.fromEntries(entries) as Record<string, string>;
  // JS puts integer-index keys (e.g. "7") before other keys, so map errors using Object.keys(answers).
  const sentAnswerRowIds = Object.keys(answers).map((k) => rowIdByLabel.get(k) ?? -1);

  if (sentAnswerRowIds.length > MAX_ANSWERS) {
    formError = `SPA keeps at most ${MAX_ANSWERS} own answers.`;
  }

  return { details, answers, sentAnswerRowIds, fieldErrors, answerErrors, formError };
}

export type MappedSaveError =
  | { conflict: true; message: string }
  | { field: DetailKey; message: string }
  | { answerRowId: number; message: string }
  | { form: string };

/** Match a core error sentence back to its detail field, answer row, conflict banner, or form banner. */
export function mapSaveError(raw: string, sentAnswerRowIds: number[]): MappedSaveError {
  const message = raw.trim() || "The profile could not be saved. Nothing was changed.";
  if (message === CONFLICT_MESSAGE || /changed in another window/i.test(message)) {
    return { conflict: true, message };
  }

  const answerMatch = message.match(/^(?:The label of answer|Answer) (\d+)\b/i);
  if (answerMatch) {
    const idx = Number(answerMatch[1]) - 1;
    const rowId = sentAnswerRowIds[idx];
    if (rowId !== undefined && rowId >= 0) return { answerRowId: rowId, message };
  }

  // The core formats detail names as `name.replace("_", " ").capitalize()`.
  const lower = message.toLowerCase();
  const byLongest = [...DETAIL_FIELDS].sort((a, b) => b.key.length - a.key.length);
  for (const def of byLongest) {
    const coreName = def.key.replaceAll("_", " ");
    const prefixes = [coreName, def.label.toLowerCase()];
    for (const p of prefixes) {
      if (lower === p || lower.startsWith(`${p} `)) {
        return { field: def.key, message };
      }
    }
  }

  return { form: message };
}

/** Whether a draft has anything saved or typed in it. */
export function hasAnyProfileData(draft: ProfileDraft): boolean {
  if (DETAIL_FIELDS.some((f) => draft.details[f.key].trim().length > 0)) return true;
  return draft.answers.some((r) => r.label.trim().length > 0 || r.value.trim().length > 0);
}
