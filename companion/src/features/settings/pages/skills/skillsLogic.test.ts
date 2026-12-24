// Self-contained unit tests for Skills page pure logic (ADR-0032, ADR-0079).
// Runnable via `pnpm test` in companion/.

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const logic = (await load("./skillsLogic.ts")) as typeof import("./skillsLogic");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

function makeSkill(overrides: Partial<import("./skillsLogic").SkillItem> = {}): import("./skillsLogic").SkillItem {
  return {
    name: "meeting-notes",
    description: "Tidy up meeting notes into action items.",
    source: "yours",
    files: [],
    scripts: [],
    size: 512,
    body_chars: 240,
    triggers: [],
    compatibility: "",
    allowed_tools: [],
    unknown_tools: [],
    digest: "abc123",
    enabled: true,
    trusted: true,
    listed: true,
    not_listed: "",
    ...overrides,
  };
}

// 1. Visibility / trust status mapping matches ADR-0079 wording.
eq(
  logic.skillStatusInfo(makeSkill({ enabled: false, listed: false, not_listed: "off" }), {}).label,
  "Off",
  "off label",
);
eq(
  logic.skillStatusInfo(makeSkill({ enabled: true, listed: false, not_listed: "too_many" }), {}).label,
  "Too many skills are on",
  "too_many label",
);
ok(
  logic
    .skillStatusInfo(makeSkill({ enabled: true, listed: false, not_listed: "too_many" }), {})
    .detail.includes("/meeting-notes"),
  "too_many detail mentions /name",
);
ok(
  logic
    .skillStatusInfo(makeSkill({ enabled: true, listed: false, not_listed: "too_many" }), {})
    .detail.includes("suggests it when a message fits"),
  "too_many detail explains suggestion",
);

const uncheckedOn = makeSkill({
  source: "imported",
  enabled: true,
  trusted: false,
  listed: false,
  not_listed: "not_trusted",
  digest: "d1",
});
eq(logic.skillStatusInfo(uncheckedOn, {}).label, "Imported, not checked yet", "not_trusted label");
ok(
  logic.skillStatusInfo(uncheckedOn, {}).detail.includes("like a web page"),
  "not_trusted detail mentions web page",
);

// An imported skill that is OFF still shows imported/unchecked status separately from on/off.
const uncheckedOff = makeSkill({
  source: "imported",
  enabled: false,
  trusted: false,
  listed: false,
  not_listed: "off",
  digest: "d1",
});
ok(logic.isImportedSkill(uncheckedOff, {}), "off imported skill is imported");
ok(!logic.isTrustedSkill(uncheckedOff, {}), "off imported skill is not trusted");
eq(logic.skillStatusInfo(uncheckedOff, {}).label, "Off", "off imported still reports Off listing status");
eq(logic.skillTrustLabel(uncheckedOff, {}), "Imported, not checked yet", "off imported trust label");

// 2. Changed since you trusted it (only when settings.skills_trusted has a non-empty differing digest).
const changed = makeSkill({
  name: "ext-helper",
  source: "imported",
  enabled: true,
  trusted: false,
  listed: false,
  not_listed: "not_trusted",
  digest: "new-digest",
});
ok(logic.hasChangedSinceTrusted(changed, { "ext-helper": "old-digest" }), "changed when mark differs");
ok(!logic.hasChangedSinceTrusted(changed, { "ext-helper": "" }), "not changed when mark is empty");
ok(!logic.hasChangedSinceTrusted(changed, {}), "not changed when mark missing");
ok(
  !logic.hasChangedSinceTrusted(makeSkill({ name: "ext-helper", source: "imported", trusted: true, digest: "d1" }), {
    "ext-helper": "d1",
  }),
  "not changed when mark matches",
);
eq(
  logic.skillTrustLabel(changed, { "ext-helper": "old-digest" }),
  "Changed since you trusted it",
  "changed trust label",
);
eq(
  logic.skillStatusInfo(changed, { "ext-helper": "old-digest" }).label,
  "Changed since you trusted it",
  "changed listing status label",
);

// 3. Empty digest means a file can't be read and can't be trusted.
const unreadable = makeSkill({
  name: "broken",
  source: "imported",
  enabled: false,
  trusted: false,
  listed: false,
  not_listed: "off",
  digest: "",
});
ok(logic.isUnreadableDigest(unreadable), "empty digest is unreadable");
ok(!logic.canTrustSkill(unreadable), "unreadable skill cannot be trusted");
ok(
  logic.hasChangedSinceTrusted(
    { ...unreadable, name: "broken" },
    { broken: "old-digest" },
  ),
  "previously trusted skill with unreadable digest flags changed",
);

// 4. Imported detection also checks membership in skills_trusted (matches core).
const markedOnly = makeSkill({ name: "once-imported", source: "yours", trusted: false, digest: "d2" });
ok(logic.isImportedSkill(markedOnly, { "once-imported": "" }), "name in trust marks counts as imported");
ok(!logic.isImportedSkill(makeSkill({ name: "mine", source: "yours" }), {}), "plain user skill is not imported");

// 5. Unchecked count banner text (singular/plural/hidden).
eq(logic.uncheckedBannerText(0), "", "banner hidden at 0");
eq(logic.uncheckedBannerText(1), "1 imported skill is not checked yet.", "singular banner");
eq(logic.uncheckedBannerText(3), "3 imported skills are not checked yet.", "plural banner");
eq(
  logic.countUncheckedImported([uncheckedOn, uncheckedOff, markedOnly, makeSkill()], { "once-imported": "" }),
  3,
  "counts every imported skill with trusted === false regardless of enabled state",
);

// 6. Control and direction characters made visible, Arabic text preserved.
const bidi = `Hello \u202Eworld\u202C\u200B!\r\nSecond\tline\u0007`;
const sanitized = logic.sanitizeUntrustedText(bidi);
ok(!sanitized.text.includes("\u202E"), "RLO removed");
ok(!sanitized.text.includes("\u202C"), "PDF removed");
ok(!sanitized.text.includes("\u200B"), "ZWSP removed");
ok(!sanitized.text.includes("\u0007"), "BEL removed");
ok(sanitized.text.includes("[U+202E]"), "RLO shown visibly");
ok(sanitized.text.includes("[U+202C]"), "PDF shown visibly");
ok(sanitized.text.includes("[U+200B]"), "ZWSP shown visibly");
ok(sanitized.text.includes("[U+0007]"), "BEL shown visibly");
ok(sanitized.text.includes("\nSecond\tline"), "newline and tab preserved");
eq(sanitized.hiddenCount, 4, "hidden char count");

const arabic = "ملخص ملاحظات الاجتماع اليومية";
const arabicClean = logic.sanitizeUntrustedText(arabic);
eq(arabicClean.text, arabic, "Arabic letters preserved untouched");
eq(arabicClean.hiddenCount, 0, "no false positives on Arabic text");

// 7. Single-line sanitization and clipping for untrusted names/descriptions/files.
const dirtyLine = "One\nTwo\u202E Three   Four";
eq(logic.sanitizeSingleLine(dirtyLine), "One Two[U+202E] Three Four", "single line collapses whitespace and reveals bidi");
eq(logic.sanitizeSingleLine("abcdefghij", 6), "abcde…", "clips long strings with ellipsis");

// 8. Text stats (characters and lines).
eq(logic.countTextStats(""), { chars: 0, lines: 0 }, "empty stats");
eq(logic.countTextStats("a\nb\nc"), { chars: 5, lines: 3 }, "3-line stats");
eq(logic.countTextStats("a\r\nb\r\n"), { chars: 4, lines: 2 }, "CRLF normalized stats");

// 9. File sorting puts scripts first and preserves original array.
const files = ["notes.md", "scripts/run.py", "assets/data.json", "helper.ps1", "web.js"];
const scripts = ["scripts/run.py", "helper.ps1", "web.js"];
const sorted = logic.sortSkillFiles(files, scripts);
eq(
  sorted.map((f) => `${f.script ? "S" : "F"}:${f.name}`),
  ["S:helper.ps1", "S:scripts/run.py", "S:web.js", "F:assets/data.json", "F:notes.md"],
  "scripts sorted first then other files alphabetically",
);
eq(files[0], "notes.md", "input array not mutated");

// 10. Search and filter across 60 skills (name, description, triggers) without reordering.
const many = Array.from({ length: 60 }, (_, i) => {
  const idx = String(i + 1).padStart(2, "0");
  return makeSkill({
    name: `skill-${idx}`,
    description: i === 12 ? "Summarize weekly reports" : `Generic helper ${idx}`,
    triggers: i === 44 ? ["tidy up meeting notes", "clean call notes"] : [],
    source: i % 10 === 0 ? "imported" : "yours",
    enabled: i % 2 === 0,
    trusted: i % 10 !== 0,
    not_listed: i % 2 !== 0 ? "off" : i % 10 === 0 ? "not_trusted" : i >= 40 ? "too_many" : "",
    listed: i % 2 === 0 && i % 10 !== 0 && i < 40,
  });
});
ok(!logic.shouldShowSkillSearch(7), "search hidden for 7 skills");
ok(logic.shouldShowSkillSearch(8), "search shown for 8 skills");
ok(logic.shouldShowSkillSearch(60), "search shown for 60 skills");

eq(logic.filterSkills(many, "", "all", {}).length, 60, "all returns 60");
eq(logic.filterSkills(many, "", "on", {}).length, 30, "on returns 30");
eq(logic.filterSkills(many, "", "unchecked", {}).length, 6, "unchecked returns 6");
eq(logic.filterSkills(many, "weekly reports", "all", {}).map((s) => s.name), ["skill-13"], "search matches description");
eq(logic.filterSkills(many, "meeting notes", "all", {}).map((s) => s.name), ["skill-45"], "search matches triggers");
eq(logic.filterSkills(many, "SKILL-09", "all", {}).map((s) => s.name), ["skill-09"], "search matches name case-insensitively");
// Order stays identical even after filtering.
eq(
  logic.filterSkills(many, "", "on", {}).slice(0, 3).map((s) => s.name),
  ["skill-01", "skill-03", "skill-05"],
  "filter preserves original alphabetical order",
);

// 11. History counts ignore skills that are no longer listed.
eq(
  logic.pickSkillHistories({ "skill-01": 2, deleted: 5, "skill-02": 0 }, many),
  { "skill-01": 2 },
  "ignores deleted and zero-count history entries",
);

// 12. Folder path formatting matches platform separator.
eq(
  logic.skillFolderPath("C:\\Users\\alex\\AppData\\Local\\SPA", "meeting-notes"),
  "C:\\Users\\alex\\AppData\\Local\\SPA\\skills\\meeting-notes",
  "windows path join",
);
eq(
  logic.skillFolderPath("/home/alex/.spa", "meeting-notes"),
  "/home/alex/.spa/skills/meeting-notes",
  "posix path join",
);
eq(logic.skillFolderPath("", "meeting-notes"), "", "empty data_dir returns empty string");

// 13. Changed-on-trust error detection.
ok(
  logic.isDigestRefusedError("The skill's files changed since you looked at them. Look again."),
  "detects core digest mismatch refusal",
);
ok(!logic.isDigestRefusedError("Network timeout"), "ignores unrelated errors");

// 14. Metadata extraction & unknown tool helper.
ok(
  logic.hasExtraMetadata(makeSkill({ triggers: ["tidy up meeting notes"] })),
  "extra metadata true for triggers",
);
ok(
  logic.hasExtraMetadata(makeSkill({ compatibility: "Windows only" })),
  "extra metadata true for compatibility",
);
ok(
  logic.hasExtraMetadata(makeSkill({ allowed_tools: ["read_file"] })),
  "extra metadata true for allowed_tools",
);
ok(!logic.hasExtraMetadata(makeSkill()), "extra metadata false when empty");

console.log("skillsLogic: all tests passed");
