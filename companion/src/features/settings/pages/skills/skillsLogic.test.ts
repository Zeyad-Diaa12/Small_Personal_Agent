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
ok(
  sanitized.text.includes("[U+202C and 1 more hidden character]"),
  "adjacent PDF+ZWSP collapsed into one mark",
);
ok(sanitized.text.includes("[U+0007]"), "BEL shown visibly");
ok(sanitized.text.includes("\nSecond\tline"), "newline and tab preserved");
eq(sanitized.hiddenCount, 4, "hidden char count");

const arabic = "ملخص ملاحظات الاجتماع اليومية";
const arabicClean = logic.sanitizeUntrustedText(arabic);
eq(arabicClean.text, arabic, "Arabic letters preserved untouched");
eq(arabicClean.hiddenCount, 0, "no false positives on Arabic text");

// 6b. All newly required invisible characters, tag sequences (U+E0000+), private use, lone surrogates,
// run collapsing, emoji exceptions, and exact file names.
const mustCatch = [
  0x00ad, 0x034f, 0x115f, 0x1160, 0x17b4, 0x17b5,
  0x180b, 0x180c, 0x180d, 0x180e, 0x2028, 0x2029,
  0x2061, 0x2062, 0x2063, 0x2064, 0x206a, 0x206b,
  0x206c, 0x206d, 0x206e, 0x206f, 0x2800, 0x3164,
  0xffa0, 0xfff9, 0xfffa, 0xfffb, 0xe000, 0xd800,
  0xe0000, 0xe0041, 0xe0fff,
];
for (const cp of mustCatch) {
  const res = logic.sanitizeUntrustedText(`x${String.fromCodePoint(cp)}y`);
  const hex = `U+${cp.toString(16).toUpperCase().padStart(4, "0")}`;
  eq(res.hiddenCount, 1, `should flag ${hex}`);
  eq(res.text, `x[${hex}]y`, `should render ${hex} via codePointAt`);
}

// Run collapsing: 42 tag characters -> single mark with count.
const tagSentence = Array.from({ length: 42 }, (_, i) => String.fromCodePoint(0xe0041 + (i % 26))).join("");
const tagResult = logic.sanitizeUntrustedText(`hi ${tagSentence}!`);
eq(tagResult.text, "hi [U+E0041 and 41 more hidden characters]!", "collapses 42 tag chars into one mark");
eq(tagResult.hiddenCount, 42, "counts all 42 hidden tag chars");

// Run collapsing singular for 2 consecutive hidden chars.
eq(
  logic.sanitizeUntrustedText(`\u200B\u200C`).text,
  "[U+200B and 1 more hidden character]",
  "singular wording for 2 consecutive hidden chars",
);

// Emoji exceptions stay intact.
for (const emoji of ["⚠️", "👨‍👩‍👧", "1️⃣", "❤️‍🔥"]) {
  const r = logic.sanitizeUntrustedText(emoji);
  eq(r.hiddenCount, 0, `emoji ${emoji} should not be flagged`);
  eq(r.text, emoji, `emoji ${emoji} preserved verbatim`);
}

// ZWJ between letters stays visible.
const letterZwj = logic.sanitizeUntrustedText("ب\u200Dا");
eq(letterZwj.hiddenCount, 1, "ZWJ between letters is still shown");
eq(letterZwj.text, "ب[U+200D]ا", "ZWJ between letters rendered as code");

// Exact file names keep multiple spaces, leading/trailing spaces, and expose CR/LF/tab.
eq(
  logic.sanitizeFileName("  notes  file\t1\n.md  "),
  "  notes  file[U+0009]1[U+000A].md  ",
  "file name preserves spaces and reveals tab/newline",
);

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

// 15. Optimistic toggle updates both enabled and listing state immediately.
eq(
  logic.applyOptimisticToggle(makeSkill({ enabled: true, listed: true, not_listed: "" }), false, {}),
  { enabled: false, listed: false, not_listed: "off" },
  "turning off clears In list to Off",
);
eq(
  logic.applyOptimisticToggle(makeSkill({ enabled: false, listed: false, not_listed: "off" }), true, {}),
  { enabled: true, listed: true, not_listed: "" },
  "turning on own skill moves off to In list",
);
eq(
  logic.applyOptimisticToggle(
    makeSkill({ source: "imported", enabled: false, trusted: false, listed: false, not_listed: "off" }),
    true,
    {},
  ),
  { enabled: true, listed: false, not_listed: "not_trusted" },
  "turning on unchecked imported skill reports not_trusted",
);

// 16. Scoped reload batching: 10 switches at 1 per second stay under 25 requests in any 10s window,
// and no announced change is ever dropped.
{
  let clock = 0;
  let nextId = 1;
  const timers = new Map<number, { at: number; fn: () => void }>();
  const requests: { t: number; method: string }[] = [];

  const scheduler = logic.createReloadScheduler(
    async (scopes) => {
      if (scopes.has("skills")) {
        requests.push({ t: clock, method: "skills.list" });
        requests.push({ t: clock, method: "settings.get" });
      }
      if (scopes.has("learning")) {
        requests.push({ t: clock, method: "learning.drafts" });
        requests.push({ t: clock, method: "learning.skill_stats" });
        requests.push({ t: clock, method: "learning.skill_history" });
      }
    },
    {
      debounceMs: 500,
      maxWaitMs: 2000,
      minIntervalMs: 2000,
      now: () => clock,
      setTimer: (fn, ms) => {
        const id = nextId++;
        timers.set(id, { at: clock + ms, fn });
        return id;
      },
      clearTimer: (h) => {
        timers.delete(h as number);
      },
    },
  );

  const advanceTo = async (target: number) => {
    while (true) {
      let earliest: { id: number; at: number; fn: () => void } | null = null;
      for (const [id, entry] of timers.entries()) {
        if (entry.at <= target && (!earliest || entry.at < earliest.at)) {
          earliest = { id, ...entry };
        }
      }
      if (!earliest) break;
      timers.delete(earliest.id);
      clock = earliest.at;
      earliest.fn();
      await Promise.resolve();
    }
    clock = target;
  };

  for (let i = 0; i < 10; i++) {
    await advanceTo(i * 1000);
    requests.push({ t: clock, method: "skills.set_enabled" });
    // Core emits skills.changed after each toggle.
    scheduler.schedule("skills");
  }
  await advanceTo(15_000);

  let maxIn10s = 0;
  for (const r of requests) {
    const count = requests.filter((x) => x.t >= r.t && x.t < r.t + 10_000).length;
    if (count > maxIn10s) maxIn10s = count;
  }
  ok(maxIn10s < 25, `expected <25 requests in any 10s window, got ${maxIn10s}`);
  const lastSwitch = requests.filter((r) => r.method === "skills.set_enabled").at(-1)!;
  const lastReload = requests.filter((r) => r.method === "skills.list").at(-1)!;
  ok(lastReload.t >= lastSwitch.t, "last skills.changed reload was not dropped");
  ok(
    !requests.some((r) => r.method.startsWith("learning.")),
    "skills.changed must not request learning.* endpoints",
  );

  // Separate learning.* event loads only learning endpoints.
  requests.length = 0;
  scheduler.schedule("learning");
  await advanceTo(20_000);
  eq(
    requests.map((r) => r.method),
    ["learning.drafts", "learning.skill_stats", "learning.skill_history"],
    "learning event loads only learning scope",
  );

  // Single burst past maxWaitMs fires within 2s (not starved forever).
  requests.length = 0;
  clock = 30_000;
  for (let t = 30_000; t <= 31_800; t += 300) {
    await advanceTo(t);
    scheduler.schedule("skills");
  }
  await advanceTo(32_100);
  ok(
    requests.some((r) => r.method === "skills.list" && r.t <= 32_000),
    "continuous burst flushes by maxWaitMs (2s)",
  );
  scheduler.cancel();
}

console.log("skillsLogic: all tests passed");
