// Self-contained tests for the automation form's mapping, validation and status helpers
// (runnable with `node companion/src/features/settings/watchDraft.test.ts`).

import type { WatchItem } from "../../core/types";

const modUrl = new URL("./watchDraft" + ".ts", import.meta.url).href;
const {
  classifyEditImpact,
  createParams,
  describeAutomationStatus,
  draftIssue,
  draftOf,
  draftProblem,
  emptyDraft,
  normalizeFolderGlob,
  resetDraftForKind,
  updateParams,
  validatePublicHttpsUrl,
} = (await import(modUrl)) as typeof import("./watchDraft");

function same(actual: unknown, expected: unknown, message: string): void {
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a !== b) throw new Error(`Assertion failed: ${message}\n  got      ${a}\n  expected ${b}`);
}

const watch = (fields: Partial<WatchItem>): WatchItem => ({
  id: "w1", name: "Stretch", kind: "time", target: { every_s: 60, label: "Stretch" }, predicate: {},
  instruction: "", level: "notice", interval_s: 60, enabled: true, revision: 3, ...fields,
});

// Nothing changed: nothing is sent, for every kind of schedule and source.
for (const w of [
  watch({}),
  watch({ target: { at: "09:00" } }),
  watch({ target: { at: "2030-01-02T03:04:38+00:00" } }), // seconds the input cannot show
  watch({ kind: "folder", target: { path: "C:\\Work", glob: "*.pdf" }, predicate: { on: "any" } }),
  watch({ kind: "mcp", target: { tool: "mcp/x/list", arguments: { box: "in" } } }),
  watch({ kind: "spa", target: { event: "task_done" } }),
]) {
  same(updateParams(w, draftOf(w)), null, `an unchanged ${w.kind} watch sends nothing`);
  same(draftProblem(draftOf(w), draftOf(w)), "", `an unchanged ${w.kind} watch can be saved`);
}

// A new repeat keeps the watch and sends the revision the user saw.
same(
  updateParams(watch({}), { ...draftOf(watch({})), everyMinutes: 5 }),
  { watch_id: "w1", revision: 3, target: { every_minutes: 5, label: "Stretch" } },
  "a new repeat",
);

// A rename changes what the reminder says, but never sets off one that already fired.
same(
  updateParams(watch({}), { ...draftOf(watch({})), name: "Walk" }),
  { watch_id: "w1", revision: 3, name: "Walk", target: { every_s: 60, label: "Walk" } },
  "a rename",
);
const fired = watch({ target: { at: "2020-01-01T10:00:00+00:00" }, paused_reason: "completed", enabled: false });
same(
  updateParams(fired, { ...draftOf(fired), name: "Walk" }),
  { watch_id: "w1", revision: 3, name: "Walk" },
  "renaming a finished reminder",
);
same(updateParams(fired, { ...draftOf(fired), timeMode: "in", inMinutes: 10 })?.enabled, true, "a new time starts it again");

// Renaming an Act folder automation sends only name and preserves Act/cursor.
const actFolder = watch({
  kind: "folder",
  level: "act",
  interval_s: 300,
  target: { path: "C:\\Work", glob: "*.pdf" },
  predicate: { on: "added", routine: [{ tool: "move_file", args: {} }] },
});
same(
  updateParams(actFolder, { ...draftOf(actFolder), name: "Invoices" }),
  { watch_id: "w1", revision: 3, name: "Invoices" },
  "renaming Act folder watch sends only name",
);
same(classifyEditImpact(actFolder, { ...draftOf(actFolder), name: "Invoices" }).resetsAct, false, "rename keeps Act");
same(
  classifyEditImpact(actFolder, { ...draftOf(actFolder), condition: "*.docx" }).resetsAct,
  true,
  "filter change resets Act",
);

// What the form does not show survives an edit, and legacy globs normalize.
const folder = watch({
  kind: "folder", target: { path: "C:\\Work", glob: "*.pdf", recursive: true }, predicate: { on: "any", routine: [{ tool: "x" }] },
});
same(
  updateParams(folder, { ...draftOf(folder), condition: "" }),
  { watch_id: "w1", revision: 3, target: { path: "C:\\Work", recursive: true } },
  "a cleared pattern",
);
same(normalizeFolderGlob("*"), "", "legacy * glob normalizes to empty");
same(normalizeFolderGlob(" *.* "), "", "legacy *.* glob normalizes to empty");
same(
  createParams({ ...emptyDraft("folder"), name: "Inbox", source: "C:\\Work", condition: "*" }).target,
  { path: "C:\\Work" },
  "createParams drops legacy * glob",
);
const page = watch({ kind: "page", target: { url: "https://a.test" }, predicate: { contains: "open", ignore_noise: true } });
same(
  updateParams(page, { ...draftOf(page), condition: "closed" }),
  { watch_id: "w1", revision: 3, predicate: { ignore_noise: true, contains: "closed" } },
  "a new word to look for",
);

// Switching kind clears source, filter, MCP args and consent, and updates default interval.
const dirtyMcp = {
  ...emptyDraft("mcp"),
  name: "Check mail",
  source: "mail__list",
  condition: "urgent",
  mcpArgs: '{"limit": 5}',
  grantMcpRead: true,
  urgent: true,
};
const connected = createParams({
  ...dirtyMcp, importance: {mentioned: "true", sender: "Editor"}, keywords: "draft\nreview",
});
same(connected.status, "proposed", "connected reads always require review");
same("grant_mcp_read" in connected, false, "review carries no premature permission");
same(connected.predicate, {
  contains: "urgent", importance: {mentioned: true, sender: "Editor"}, match_any: ["draft", "review"],
}, "connected reads can match metadata and keywords");
const afterSwitch = resetDraftForKind(dirtyMcp, "page");
same(afterSwitch.name, "Check mail", "kind switch keeps name");
same(afterSwitch.source, "", "kind switch clears source");
same(afterSwitch.condition, "", "kind switch clears condition");
same(afterSwitch.mcpArgs, "", "kind switch clears MCP args");
same(afterSwitch.grantMcpRead, false, "kind switch clears MCP consent");
same(afterSwitch.intervalS, 3600, "kind switch sets page default interval");

// Creating and field-linked validation.
const time = { ...emptyDraft("time"), name: " Stretch ", everyMinutes: 1 };
same(createParams(time).level, "suggest", "new reminders notify by default");
same(draftOf(watch({target: {in_minutes: 7}})).inMinutes, 7, "keep a pending relative delay");
same(createParams(time).target, { every_minutes: 1, label: "Stretch" }, "a repeating reminder");
same("interval_s" in createParams(time), false, "a reminder has no check interval");
same(draftProblem({ ...time, timeMode: "date", dateAt: "2020-01-01T10:00" }), "Pick a time that is still ahead.", "a past date");
same(draftProblem({ ...time, everyMinutes: 0 }), "Repeat every 1 minute or more.", "too often");
same(draftIssue(emptyDraft("folder"))?.field, "name", "empty name reports name field issue");
same(
  draftIssue({ ...emptyDraft("mcp"), name: "Mail", source: "srv__list", mcpArgs: "[1,2]" })?.field,
  "mcpArgs",
  "non-object MCP JSON reports mcpArgs field issue",
);

// Public HTTPS URL and SPA event validation.
same(validatePublicHttpsUrl("https://example.com/status"), "", "valid public HTTPS URL");
same(Boolean(validatePublicHttpsUrl("http://example.com")), true, "rejects http");
same(Boolean(validatePublicHttpsUrl("https://localhost:8080/a")), true, "rejects localhost");
same(Boolean(validatePublicHttpsUrl("https://192.168.1.10/a")), true, "rejects private IP");
same(
  draftIssue({ ...emptyDraft("spa"), name: "Self loop", source: "notice_created" })?.field,
  "source",
  "rejects unsupported SPA event on create",
);
same(
  draftIssue({ ...emptyDraft("spa"), name: "Task failed", source: "task_failed" }),
  null,
  "accepts supported SPA event",
);

// Honest status classification: proposed, running, paused, held, completed, global off.
same(
  describeAutomationStatus(watch({ status: "proposed", proposed: true }), { globalPaused: false, proactivity: "notice" }).state,
  "proposed",
  "proposed status",
);
same(
  describeAutomationStatus(watch({ paused_reason: "completed", enabled: false }), { globalPaused: false, proactivity: "notice" }).state,
  "completed",
  "completed status",
);
const heldGrant = describeAutomationStatus(
  watch({ paused_reason: "mcp_grant_revoked", enabled: false }),
  { globalPaused: false, proactivity: "suggest" },
);
same(heldGrant.state, "held", "held status for revoked grant");
same(heldGrant.recovery, "edit", "revoked grant recovery action");
same(
  describeAutomationStatus(watch({ enabled: true }), { globalPaused: false, proactivity: "off" }).state,
  "off",
  "global off status",
);
same(
  describeAutomationStatus(watch({ enabled: true, level: "suggest" }), { globalPaused: false, proactivity: "suggest" }).badge,
  "Running · Suggest",
  "running status",
);

console.log("watchDraft: all tests passed");
