// Pure helpers for the Agent profile approval card (ADR-0077).
// Guarantees open cards show readable names, exact address, and values only while pending,
// and finished cards drop every value, element number (`n`), and profile revision.

import type { Approval, ProfileApprovalField, ProfileApprovalValue } from "../../core/types";

export const PROFILE_TOOL = "browser_fill_profile";

export const PROFILE_DETAIL_LABELS: Record<string, string> = {
  full_name: "Full name",
  given_name: "First name",
  family_name: "Last name",
  email: "Email",
  phone: "Phone",
  company: "Company",
  job_title: "Job title",
  street: "Street",
  street2: "Second address line",
  city: "City",
  region: "Region",
  postcode: "Postcode",
  country: "Country",
  birthday: "Birthday",
  website: "Website",
};

export function isProfileApproval(approval: Pick<Approval, "tool"> | null | undefined): boolean {
  return approval?.tool === PROFILE_TOOL;
}

export function isKnownDetail(detail: string): boolean {
  return Object.prototype.hasOwnProperty.call(PROFILE_DETAIL_LABELS, detail);
}

/** Readable name for a detail key; own answers keep the user's label. */
export function profileDetailLabel(detail: string): string {
  if (isKnownDetail(detail)) return PROFILE_DETAIL_LABELS[detail];
  return detail.trim() || "Own answer";
}

export interface ProfileCardRow {
  field: string;
  detailLabel: string;
  value: string;
  own: boolean;
  replaces: boolean;
}

export interface ProfileCardData {
  address: string;
  rows: ProfileCardRow[];
  alreadyAllowedCount: number;
  ownOnly: boolean;
}

function asFields(args: Record<string, unknown> | undefined): ProfileApprovalField[] {
  const raw = args?.fields;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (item): item is ProfileApprovalField =>
      Boolean(item) && typeof item === "object" && typeof (item as any).detail === "string",
  );
}

function asValues(values: unknown): ProfileApprovalValue[] {
  if (!Array.isArray(values)) return [];
  return values.filter(
    (item): item is ProfileApprovalValue =>
      Boolean(item) &&
      typeof item === "object" &&
      typeof (item as any).detail === "string" &&
      typeof (item as any).value === "string",
  );
}

/** View model for an open `browser_fill_profile` approval card. Never exposes `n` or `revision`. */
export function buildProfileCardData(approval: Approval): ProfileCardData {
  const address = typeof approval.arguments?.address === "string" ? approval.arguments.address : "";
  const fields = asFields(approval.arguments);
  const values = asValues(approval.values);

  const byN = new Map<number, ProfileApprovalField>();
  for (const f of fields) {
    if (typeof f.n === "number") byN.set(f.n, f);
  }

  const shownNs = new Set<number>();
  const rows: ProfileCardRow[] = values.map((v) => {
    if (typeof v.n === "number") shownNs.add(v.n);
    const meta = typeof v.n === "number" ? byN.get(v.n) : undefined;
    const own = !isKnownDetail(v.detail);
    return {
      field: String(v.field ?? meta?.field ?? "").trim() || "(no label)",
      detailLabel: profileDetailLabel(v.detail),
      value: v.value,
      own,
      replaces: Boolean(meta?.replaces),
    };
  });

  let alreadyAllowedCount = 0;
  for (const f of fields) {
    if (typeof f.n === "number" ? !shownNs.has(f.n) : rows.length === 0) {
      alreadyAllowedCount += 1;
    }
  }

  const ownOnly =
    rows.length > 0 ? rows.every((r) => r.own) : !approval.scopes.includes("task");

  return { address, rows, alreadyAllowedCount, ownOnly };
}

export interface FinishedProfileDetail {
  name: string;
  own: boolean;
}

export interface FinishedProfileCard {
  address: string;
  answer: "approve" | "reject";
  details: FinishedProfileDetail[];
  alreadyAllowedCount: number;
}

/** Value-free finished form of a profile approval card: only address, outcome, and detail names. */
export function finishedProfileCard(
  approval: Approval,
  answer: "approve" | "reject",
): FinishedProfileCard {
  const address = typeof approval.arguments?.address === "string" ? approval.arguments.address : "";
  const fields = asFields(approval.arguments);
  const values = asValues(approval.values);

  const source: { detail: string }[] = values.length > 0 ? values : fields;
  const seen = new Set<string>();
  const details: FinishedProfileDetail[] = [];
  for (const item of source) {
    const own = !isKnownDetail(item.detail);
    const name = profileDetailLabel(item.detail);
    const key = `${own ? "own" : "std"}:${name.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    details.push({ name, own });
  }

  const shownNs = new Set<number>(
    values.map((v) => v.n).filter((n): n is number => typeof n === "number"),
  );
  const alreadyAllowedCount =
    values.length > 0 ? fields.filter((f) => typeof f.n === "number" && !shownNs.has(f.n)).length : 0;

  return { address, answer, details, alreadyAllowedCount };
}
