// Self-contained tests for the Agent profile settings logic (ADR-0077)
// (runnable via `pnpm test` in companion/).

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  CONFLICT_MESSAGE,
  DETAIL_FIELDS,
  MAX_ANSWERS,
  MAX_CHARS,
  emptyDraft,
  fromServerProfile,
  isDraftDirty,
  mapSaveError,
  needsSeparateNameFields,
  prepareSavePayload,
  splitNamePreview,
} = (await load("./webProfile.ts")) as typeof import("./webProfile");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. All 15 standard detail fields exist in the expected order.
eq(
  DETAIL_FIELDS.map((f) => f.key),
  [
    "full_name",
    "given_name",
    "family_name",
    "email",
    "phone",
    "company",
    "job_title",
    "street",
    "street2",
    "city",
    "region",
    "postcode",
    "country",
    "birthday",
    "website",
  ],
  "detail field keys match core DETAILS",
);
eq(MAX_ANSWERS, 20, "max answers is 20");
eq(MAX_CHARS, 200, "max chars is 200");

// 2. Name splitting preview and separate field display.
eq(splitNamePreview("Alex Doe"), { given_name: "Alex", family_name: "Doe" }, "two words split");
eq(splitNamePreview("  Alex   Doe  "), { given_name: "Alex", family_name: "Doe" }, "extra spaces trimmed");
eq(splitNamePreview("Alex"), null, "one word does not split");
eq(splitNamePreview("Alex Sam Doe"), null, "three words do not split");
eq(splitNamePreview(""), null, "empty does not split");

ok(!needsSeparateNameFields(emptyDraft()), "empty draft hides separate names");
ok(
  !needsSeparateNameFields({ ...emptyDraft(), details: { ...emptyDraft().details, full_name: "Alex Doe" } }),
  "two-word full name hides separate names",
);
ok(
  needsSeparateNameFields({ ...emptyDraft(), details: { ...emptyDraft().details, full_name: "Alex" } }),
  "one-word full name asks for separate names",
);
ok(
  needsSeparateNameFields({ ...emptyDraft(), details: { ...emptyDraft().details, full_name: "Alex Sam Doe" } }),
  "three-word full name asks for separate names",
);
ok(
  needsSeparateNameFields({
    ...emptyDraft(),
    details: { ...emptyDraft().details, full_name: "Alex Doe", given_name: "Alexander" },
  }),
  "explicit given_name shows separate names",
);

// 3. Round-trip from server profile and dirty tracking.
const loaded = fromServerProfile({
  available: true,
  reason: "",
  unreadable: false,
  details: { full_name: "Alex Doe", email: "alex@example.org" },
  answers: { "Student number": "12345", "Shirt size": "M" },
  revision: "rev-1",
});
eq(loaded.details.full_name, "Alex Doe", "loaded full_name");
eq(loaded.details.email, "alex@example.org", "loaded email");
eq(loaded.details.city, "", "missing detail defaults to empty string");
eq(loaded.answers.length, 2, "loaded two answers");
eq(loaded.answers[0].label, "Student number", "first answer label");
eq(loaded.answers[0].value, "12345", "first answer value");

ok(!isDraftDirty(loaded, loaded), "identical draft is not dirty");
const editedEmail = { ...loaded, details: { ...loaded.details, email: "alex2@example.org" } };
ok(isDraftDirty(editedEmail, loaded), "changed email is dirty");
const editedAnswer = {
  ...loaded,
  answers: [loaded.answers[0], { ...loaded.answers[1], value: "L" }],
};
ok(isDraftDirty(editedAnswer, loaded), "changed answer is dirty");
const addedBlank = {
  ...loaded,
  answers: [...loaded.answers, { id: 99, label: "", value: "" }],
};
ok(!isDraftDirty(addedBlank, loaded), "trailing completely blank row is not dirty");

// 4. prepareSavePayload sends all non-empty details and valid answers, tracking sent row ids.
const draftWithEmpty = {
  details: { ...emptyDraft().details, full_name: " Alex Doe ", email: "alex@example.org", city: "  " },
  answers: [
    { id: 10, label: "", value: "" },
    { id: 11, label: "Student number", value: "12345" },
    { id: 12, label: "", value: "missing-label-val" },
  ],
};
const prepared = prepareSavePayload(draftWithEmpty);
eq(prepared.details, { full_name: "Alex Doe", email: "alex@example.org" }, "trimmed non-empty details");
eq(prepared.answers, { "Student number": "12345", "": "missing-label-val" }, "value-only row sent for core error");
eq(prepared.sentAnswerRowIds, [11, 12], "sent row ids align with 1-based answer positions");
eq(prepared.fieldErrors, {}, "no local field errors");
eq(prepared.answerErrors, {}, "no local answer errors");
eq(prepared.formError, "", "no local form error");

// Duplicate labels (ignoring case/spaces/punctuation like core squash) are caught locally.
const dupPrepared = prepareSavePayload({
  details: emptyDraft().details,
  answers: [
    { id: 1, label: "Shirt size", value: "M" },
    { id: 2, label: "shirt-size", value: "L" },
  ],
});
ok(Boolean(dupPrepared.answerErrors[2]), "duplicate answer label flagged on second row");

// More than 20 answers caught locally.
const tooMany = prepareSavePayload({
  details: emptyDraft().details,
  answers: Array.from({ length: 21 }, (_, i) => ({ id: i + 1, label: `Q${i + 1}`, value: `A${i + 1}` })),
});
ok(tooMany.formError.includes("20"), "more than 20 answers produces form error");

// Label without answer warns the user before saving.
const labelOnly = prepareSavePayload({
  details: emptyDraft().details,
  answers: [{ id: 5, label: "Badge number", value: "   " }],
});
ok(Boolean(labelOnly.answerErrors[5]), "label without value reports row error");

// 5. Mapping server error sentences back to the exact field, answer row, conflict, or form banner.
const rowIds = [11, 12, 13];
eq(
  mapSaveError("Email looks like a card number. SPA keeps no passwords.", rowIds),
  { field: "email", message: "Email looks like a card number. SPA keeps no passwords." },
  "email error mapped",
);
eq(
  mapSaveError("Full name is longer than 200 characters.", rowIds),
  { field: "full_name", message: "Full name is longer than 200 characters." },
  "full_name error mapped",
);
eq(
  mapSaveError("Street2 is longer than 200 characters.", rowIds),
  { field: "street2", message: "Street2 is longer than 200 characters." },
  "street2 error mapped",
);
eq(
  mapSaveError("Job title looks like a bank account number (IBAN).", rowIds),
  { field: "job_title", message: "Job title looks like a bank account number (IBAN)." },
  "job_title error mapped",
);
eq(
  mapSaveError("Answer 3 can't be kept. SPA keeps no passwords, codes, PINs, card or bank account details.", rowIds),
  { answerRowId: 13, message: "Answer 3 can't be kept. SPA keeps no passwords, codes, PINs, card or bank account details." },
  "answer 3 error mapped to row id 13",
);
eq(
  mapSaveError("The label of answer 2 is already one of your details above.", rowIds),
  { answerRowId: 12, message: "The label of answer 2 is already one of your details above." },
  "label of answer 2 mapped to row id 12",
);
eq(
  mapSaveError(CONFLICT_MESSAGE, rowIds),
  { conflict: true, message: CONFLICT_MESSAGE },
  "conflict error detected",
);
eq(
  mapSaveError("SPA keeps at most 20 own answers.", rowIds),
  { form: "SPA keeps at most 20 own answers." },
  "fallback form error",
);

// 6. Arabic own answer label and value work without breaking.
const arabic = prepareSavePayload({
  details: { ...emptyDraft().details, full_name: "أحمد علي" },
  answers: [{ id: 1, label: "الرقم الجامعي", value: "٩٨٧٦٥" }],
});
eq(arabic.details.full_name, "أحمد علي", "arabic full name preserved");
eq(arabic.answers["الرقم الجامعي"], "٩٨٧٦٥", "arabic answer preserved");

console.log("webProfile: all tests passed");
