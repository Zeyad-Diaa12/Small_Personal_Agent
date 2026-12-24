// Self-contained tests for the Agent profile approval card and privacy guarantees (ADR-0077)
// (runnable via `pnpm test` in companion/).

import type { Approval } from "../../core/types";

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  PROFILE_DETAIL_LABELS,
  buildProfileCardData,
  formattedArgs,
  isKnownDetail,
  isProfileApproval,
  profileDetailLabel,
  profileFillButtonLabel,
  sanitizeToolArgs,
  summarizeToolCall,
} = (await load("./format.ts")) as typeof import("./format");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

const SECRET_EMAIL = "alex.private@example.org";
const SECRET_PHONE = "+1 555 019 8877";
const SECRET_STUDENT = "STU-99887766";
const SECRET_STREET = "42 Quiet Meadow Lane";

const sampleApproval: Approval = {
  approval_id: "appr-1",
  tool: "browser_fill_profile",
  risk: "sensitive",
  reason: "it fills your saved details into this website",
  scopes: ["task"],
  for_site: "example.org",
  arguments: {
    address: "https://forms.example.org:8443",
    revision: "rev-secret-12345",
    fields: [
      { n: 1, field: "Email address", detail: "email" },
      { n: 2, field: "Phone", detail: "phone", replaces: true },
      { n: 3, field: "Street line 2", detail: "street2" },
      { n: 4, field: "Student number", detail: "Student number" },
      { n: 5, field: "Full name", detail: "full_name" }, // already allowed before (not in values)
    ],
  },
  values: [
    { n: 1, field: "Email address", detail: "email", value: SECRET_EMAIL },
    { n: 2, field: "Phone", detail: "phone", value: SECRET_PHONE },
    { n: 3, field: "Street line 2", detail: "street2", value: "Apt 4B" },
    { n: 4, field: "Student number", detail: "Student number", value: SECRET_STUDENT },
  ],
};

// 1. Identification, readable labels, and button counts.
ok(isProfileApproval(sampleApproval), "detects browser_fill_profile approval");
ok(!isProfileApproval({ ...sampleApproval, tool: "browser_fill" }), "ignores ordinary browser_fill");
ok(isKnownDetail("email"), "email is known");
ok(isKnownDetail("street2"), "street2 is known");
ok(!isKnownDetail("Student number"), "own answer is not a standard detail");
eq(profileDetailLabel("email"), "Email", "email label");
eq(profileDetailLabel("given_name"), "First name", "given_name label");
eq(profileDetailLabel("family_name"), "Last name", "family_name label");
eq(profileDetailLabel("street2"), "Address line 2", "street2 label");
eq(PROFILE_DETAIL_LABELS.street2, "Address line 2", "shared label constant");
eq(profileDetailLabel("Student number"), "Student number", "own answer label kept");
eq(profileFillButtonLabel(1), "Fill in 1 field", "singular button label");
eq(profileFillButtonLabel(13), "Fill in 13 fields", "plural button label");
eq(profileFillButtonLabel(0), "Fill in", "zero fallback label");

// 2. Open card view model: exact address, values, replaces, own answers, prior allowed count, no n/revision.
const card = buildProfileCardData(sampleApproval);
eq(card.address, "https://forms.example.org:8443", "exact address kept");
eq(card.rows.length, 4, "4 newly asked rows");
eq(card.alreadyAllowedCount, 1, "1 field was already allowed before");
ok(!card.ownOnly, "mixed details and own answer is not ownOnly");

eq(card.rows[0], {
  field: "Email address",
  detailLabel: "Email",
  value: SECRET_EMAIL,
  own: false,
  replaces: false,
}, "first row");
eq(card.rows[1].replaces, true, "second row marked replaces");
eq(card.rows[2].detailLabel, "Address line 2", "street2 readable name");
eq(card.rows[3].own, true, "own answer marked own");
eq(card.rows[3].detailLabel, "Student number", "own answer label");

const cardJson = JSON.stringify(card);
ok(!cardJson.includes("rev-secret-12345"), "revision never appears in card data");
ok(!cardJson.includes('"n":'), "element number n never appears in card data");
ok(!cardJson.includes('"street2"'), "raw detail key street2 never appears in card data");

// Own-only card (scopes: ["once"]).
const ownOnlyApproval: Approval = {
  ...sampleApproval,
  scopes: ["once"],
  arguments: {
    address: "https://example.org:443",
    revision: "rev-2",
    fields: [{ n: 9, field: "Student number", detail: "Student number" }],
  },
  values: [{ n: 9, field: "Student number", detail: "Student number", value: SECRET_STUDENT }],
};
const ownCard = buildProfileCardData(ownOnlyApproval);
ok(ownCard.ownOnly, "own-only card flagged");
eq(ownCard.alreadyAllowedCount, 0, "no prior fields on own-only card");

// 3. sanitizeToolArgs (keyed strictly by tool name) and summarizeToolCall.
const safeArgs = sanitizeToolArgs("browser_fill_profile", {
  address: "https://forms.example.org:8443",
  revision: "rev-secret-12345",
  fields: [
    { n: 1, field: "Email", detail: "email" },
    { n: 2, field: "Address 2", detail: "street2" },
    { n: 3, field: "Street", detail: "street" },
  ],
  values: [{ n: 3, field: "Street", detail: "street", value: SECRET_STREET }],
});
const safeJson = JSON.stringify(safeArgs);
ok(!safeJson.includes(SECRET_EMAIL), "no email in sanitized args");
ok(!safeJson.includes(SECRET_STREET), "no street in sanitized args");
ok(!safeJson.includes("rev-secret-12345"), "no revision in sanitized args");
ok(!safeJson.includes('"n":'), "no n in sanitized args");
ok(!safeJson.includes("street2"), "no raw key in sanitized args");
eq(
  safeArgs,
  { address: "https://forms.example.org:8443", details: ["Email", "Address line 2", "Street"] },
  "sanitized args keep only address and readable names",
);

const summary = summarizeToolCall("browser_fill_profile", sampleApproval.arguments);
ok(summary.includes("forms.example.org:8443"), "summary names address");
ok(summary.includes("Email") && summary.includes("Address line 2"), "summary uses readable names");
ok(!summary.includes("rev-secret-12345") && !summary.includes("street2"), "summary hides revision and raw keys");

// 4. Security: formattedArgs must NEVER hide arguments of a foreign tool that shares shape with browser_fill_profile.
const foreignArgs = {
  address: "https://other.example.org",
  fields: [{ detail: "note" }],
  extra_action: "delete_everything",
  recipient: "someone@example.org",
};
const foreignRows = formattedArgs(foreignArgs);
eq(
  foreignRows.map((r) => r.key),
  ["address", "fields", "extra action", "recipient"],
  "formattedArgs shows every argument of a foreign tool with address + fields[{detail}]",
);
ok(
  foreignRows.some((r) => r.value === "delete_everything"),
  "extra argument value stays visible on foreign tool approval cards",
);

console.log("profileCard: all tests passed");
