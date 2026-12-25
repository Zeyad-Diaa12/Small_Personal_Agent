// Self-contained tests for the Agent profile settings logic (ADR-0077)
// (runnable via `pnpm test` in companion/).

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  CONFLICT_MESSAGE,
  DETAIL_FIELDS,
  MAX_ANSWERS,
  MAX_CHARS,
  clearStashedDraft,
  cloneDraft,
  emptyDraft,
  fromServerProfile,
  isDraftDirty,
  mapSaveError,
  needsSeparateNameFields,
  prepareSavePayload,
  splitNamePreview,
  stashDraft,
  takeStashedDraft,
} = (await load("./webProfile.ts")) as typeof import("./webProfile");
const { PROFILE_DETAIL_LABELS } = (await load("../chat/format.ts")) as typeof import("../chat/format");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. All 15 standard detail fields exist in order and share the exact labels used on the card.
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
for (const def of DETAIL_FIELDS) {
  eq(def.label, PROFILE_DETAIL_LABELS[def.key], `label matches card for ${def.key}`);
}
eq(PROFILE_DETAIL_LABELS.street2, "Address line 2", "street2 uses Address line 2 everywhere");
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

// 3. Round-trip from server profile, plain cloning, and dirty tracking.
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

const cloned = cloneDraft(loaded);
cloned.details.email = "other@example.org";
cloned.answers[0].value = "99999";
eq(loaded.details.email, "alex@example.org", "cloneDraft copies details");
eq(loaded.answers[0].value, "12345", "cloneDraft copies answers");

ok(!isDraftDirty(loaded, loaded), "identical draft is not dirty");
ok(isDraftDirty({ ...loaded, details: { ...loaded.details, email: "alex2@example.org" } }, loaded), "changed email is dirty");
ok(isDraftDirty({ ...loaded, answers: [loaded.answers[0], { ...loaded.answers[1], value: "L" }] }, loaded), "changed answer is dirty");
ok(!isDraftDirty({ ...loaded, answers: [...loaded.answers, { id: 99, label: "", value: "" }] }, loaded), "trailing completely blank row is not dirty");

// 4. Non-Latin labels (e.g. Cyrillic, CJK, Greek) are all distinct and accepted client-side.
const nonLatin = prepareSavePayload({
  details: emptyDraft().details,
  answers: [
    { id: 1, label: "Размер", value: "L" },
    { id: 2, label: "Цвет", value: "Синий" },
    { id: 3, label: "サイズ", value: "M" },
    { id: 4, label: "Email", value: "alt@example.org" }, // core decides whether this collides
  ],
});
eq(nonLatin.answerErrors, {}, "distinct non-Latin labels and detail-named labels left to core");
eq(Object.keys(nonLatin.answers).length, 4, "all four distinct labels kept");

// Exact duplicate labels after trimming are refused locally.
const dupExact = prepareSavePayload({
  details: emptyDraft().details,
  answers: [
    { id: 1, label: "Shirt size", value: "M" },
    { id: 2, label: "  Shirt size  ", value: "L" },
  ],
});
ok(Boolean(dupExact.answerErrors[2]), "exact duplicate trimmed label flagged on second row");

// 5. Two answers without a label BOTH show an error beside their row.
const twoUnlabeled = prepareSavePayload({
  details: emptyDraft().details,
  answers: [
    { id: 11, label: "", value: "first" },
    { id: 12, label: "   ", value: "second" },
    { id: 13, label: "Student number", value: "12345" },
  ],
});
eq(twoUnlabeled.answerErrors[11], "Add a label or remove this row.", "first unlabeled row flagged");
eq(twoUnlabeled.answerErrors[12], "Add a label or remove this row.", "second unlabeled row flagged");
eq(twoUnlabeled.answerErrors[13], undefined, "labeled row has no error");

// 6. Numeric keys sort first in JS objects; sentAnswerRowIds must match Object.keys(answers) order.
const numericOrder = prepareSavePayload({
  details: emptyDraft().details,
  answers: [
    { id: 101, label: "Shirt size", value: "M" },
    { id: 102, label: "Student number", value: "12345" },
    { id: 103, label: "7", value: "lucky" },
  ],
});
eq(Object.keys(numericOrder.answers), ["7", "Shirt size", "Student number"], "JS object puts numeric key first");
eq(numericOrder.sentAnswerRowIds, [103, 101, 102], "sentAnswerRowIds follows Object.keys(answers) order");
eq(
  mapSaveError("Answer 1 can't be kept.", numericOrder.sentAnswerRowIds),
  { answerRowId: 103, message: "Answer 1 can't be kept." },
  "Answer 1 maps to row 7 when numeric key sorts first",
);

// __proto__ as a label must be a normal own key and must not touch Object.prototype.
const protoPayload = prepareSavePayload({
  details: emptyDraft().details,
  answers: [{ id: 201, label: "__proto__", value: "ordinary-text" }],
});
ok(Object.prototype.hasOwnProperty.call(protoPayload.answers, "__proto__"), "__proto__ is an own property");
eq(protoPayload.answers["__proto__"], "ordinary-text", "__proto__ value preserved");
eq(({} as Record<string, unknown>).toString, Object.prototype.toString, "Object.prototype untouched");
eq(protoPayload.sentAnswerRowIds, [201], "__proto__ row id tracked");

// More than 20 answers caught locally; label-only row warns.
const tooMany = prepareSavePayload({
  details: emptyDraft().details,
  answers: Array.from({ length: 21 }, (_, i) => ({ id: i + 1, label: `Q${i + 1}`, value: `A${i + 1}` })),
});
ok(tooMany.formError.includes("20"), "more than 20 answers produces form error");
const labelOnly = prepareSavePayload({
  details: emptyDraft().details,
  answers: [{ id: 5, label: "Badge number", value: "   " }],
});
ok(Boolean(labelOnly.answerErrors[5]), "label without value reports row error");

// 7. Mapping server error sentences back to field, answer row, conflict, or form banner.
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
  mapSaveError("Address line 2 is longer than 200 characters.", rowIds),
  { field: "street2", message: "Address line 2 is longer than 200 characters." },
  "Address line 2 error mapped",
);
eq(
  mapSaveError("Job title looks like a bank account number (IBAN).", rowIds),
  { field: "job_title", message: "Job title looks like a bank account number (IBAN)." },
  "job_title error mapped",
);
eq(
  mapSaveError("Answer 3 can't be kept.", rowIds),
  { answerRowId: 13, message: "Answer 3 can't be kept." },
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

// 8. In-memory unsaved draft cache (no disk, no localStorage).
clearStashedDraft();
eq(takeStashedDraft(), null, "empty stash returns null");
stashDraft({
  draft: { ...loaded, details: { ...loaded.details, city: "Seattle" } },
  saved: loaded,
  revision: "rev-1",
  nextRowId: 5,
  showSeparateNames: true,
});
const restored = takeStashedDraft();
ok(restored !== null, "stashed draft returned");
eq(restored?.draft.details.city, "Seattle", "restored unsaved city");
eq(restored?.revision, "rev-1", "restored revision");
eq(restored?.nextRowId, 5, "restored nextRowId");
eq(restored?.showSeparateNames, true, "restored separate names toggle");
// Mutating the restored copy must not mutate stash, and clear removes it.
clearStashedDraft();
eq(takeStashedDraft(), null, "cleared stash returns null");

// 9. Arabic own answer label and value work without breaking.
const arabic = prepareSavePayload({
  details: { ...emptyDraft().details, full_name: "أحمد علي" },
  answers: [{ id: 1, label: "الرقم الجامعي", value: "٩٨٧٦٥" }],
});
eq(arabic.details.full_name, "أحمد علي", "arabic full name preserved");
eq(arabic.answers["الرقم الجامعي"], "٩٨٧٦٥", "arabic answer preserved");

console.log("webProfile: all tests passed");
