// Self-contained tests for Activity log formatting and retention options (ADR-0073).
// Runnable via `pnpm test` in companion/.

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  LOG_DAY_OPTIONS,
  answerSummary,
  entryNote,
  argSummaryRows,
  entryTone,
  errorSummary,
  formatArgValue,
  formatCharCount,
  formatSent,
  hasLogDays,
  kindTone,
  resultSummary,
} = (await load("./activityFormat.ts")) as typeof import("./activityFormat");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. Retention options match contract (7, 30, 90, 0).
eq(
  LOG_DAY_OPTIONS.map((o) => [o.value, o.label]),
  [
    [7, "7 days"],
    [30, "30 days"],
    [90, "90 days"],
    [0, "No limit"],
  ],
  "log_days options",
);
eq(hasLogDays({ log_days: 30 }), true, "30 is present");
eq(hasLogDays({ log_days: 0 }), true, "0 (no limit) is present");
eq(hasLogDays({}), false, "missing on older core");
eq(hasLogDays(null), false, "null settings");

// 2. Sizes, results, and hashes.
eq(formatCharCount(0), "0 characters", "0 chars");
eq(formatCharCount(1), "1 character", "1 char");
eq(formatCharCount(1234), "1,234 characters", "thousands separator");

eq(resultSummary({ kind: "tool_result", result: "hello world" }), { text: "hello world" }, "older core text result");
eq(
  resultSummary({ kind: "tool_result", result_chars: 1234, result_hash: "a1b2c3d4e5f6" }),
  { size: "1,234 characters", hash: "a1b2c3d4e5f6" },
  "hashed result size",
);
eq(resultSummary({ kind: "tool_result" }), null, "empty result");

// 3. Errors, error_category, and new kinds.
eq(errorSummary({ kind: "tool_result", error_category: "timeout" }), { category: "timeout" }, "category only");
eq(errorSummary({ kind: "tool_result", error: "Connection closed" }), { text: "Connection closed" }, "error only");
eq(
  errorSummary({ kind: "tool_result", error_category: "timeout", error: "Timed out after 10s" }),
  { category: "timeout", text: "Timed out after 10s" },
  "category and error",
);
eq(
  errorSummary({ kind: "policy_error", tool: "read_file", error: "ValueError" }),
  { text: "ValueError" },
  "policy_error error kind",
);

eq(kindTone("policy_error"), "bad", "policy_error tone");
eq(kindTone("log_cleared"), "", "log_cleared tone");
eq(entryTone({ kind: "tool_result", result_chars: 40, result_hash: "0123456789ab" }), "ok", "ok result tone");
eq(entryTone({ kind: "tool_result", error_category: "timeout" }), "bad", "failed result with category tone");
eq(entryTone({ kind: "tool_result", error: "boom" }), "bad", "failed result with error tone");
eq(entryTone({ kind: "tool_result", ok: false }), "bad", "failed result with ok=false tone");

// 4. sent values in plain words.
eq(formatSent("submitted"), "A form was sent", "submitted");
eq(formatSent("requested"), "Something may have been sent", "requested");
eq(formatSent("pressed"), "Something may have been sent", "pressed");
eq(formatSent("other"), "Something may have been sent", "unknown sent fallback");
eq(formatSent(undefined), null, "absent sent");

// 5. Long arguments and answers ({ chars, hash }) render as size.
eq(answerSummary({ chars: 1234, hash: "deadbeef1234" }), "Answer of 1,234 characters", "long answer");
eq(answerSummary("Done."), "Done.", "short answer");
eq(answerSummary(undefined), "", "no answer");
eq(entryNote({ kind: "task_completed", answer: "Done." }), "Done.", "a finished task shows its answer");
eq(entryNote({ kind: "cleanup_failed", part: "chats" }).includes("saved chats"), true, "what was not cleaned");
eq(entryNote({ kind: "tool_result", answer: "x" }), "", "other entries have no note");
eq(formatArgValue({ chars: 1234, hash: "deadbeef1234" }), "1,234 characters", "hashed arg size");
eq(formatArgValue("short.txt"), "short.txt", "short string arg");
eq(formatArgValue({ nested: { chars: 500, hash: "001122334455" } }), '{"nested":"500 characters"}', "nested hashed arg");

const rows = argSummaryRows({
  path: "C:\\Users\\Alex\\notes.txt",
  content: { chars: 2048, hash: "112233445566" },
});
eq(rows.length, 2, "two arg rows");
eq(rows[0].key, "path", "path key");
eq(rows[1].key, "content", "content key");
eq(rows[1].value, "2,048 characters", "content displayed as size");
ok(Boolean(rows[1].title?.includes("112233445566")), "hash preserved in title");

console.log("activityFormat: all tests passed");
