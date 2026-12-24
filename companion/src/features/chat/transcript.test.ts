// Self-contained tests for chat activity grouping & tool call formatting
// (runnable via `pnpm test` in companion/).

import type { ChatItem } from "../../core/types";

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const { argRows, cutShort, ending, formatDuration, formattedArgs, groupChatRows, scopeLabel, summarizeToolCall } = (await load("./format.ts")) as typeof import("./format");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. Readable one-line tool summaries (commands, files, nested MCP payloads).
eq(summarizeToolCall("run_command", { command: "git status --short" }), "git status --short", "command summary");
eq(
  summarizeToolCall("read_file", { path: "C:/workspace/docs/notes/plan.md" }),
  "C:/workspace/docs/notes/plan.md",
  "file path summary",
);
eq(
  summarizeToolCall("gateway__multi_execute", {
    tools: [{ tool_slug: "GMAIL_SEND_EMAIL", arguments: { to: "a@example.com" } }],
  }),
  "GMAIL_SEND_EMAIL",
  "nested MCP tool slug summary",
);
eq(
  summarizeToolCall("gateway__manage_connections", { toolkits: ["gmail"] }),
  "gmail",
  "string array summary",
);

// 2. Every argument the core sends is shown, under its own name (ADR-0073): the core has already
// taken out SPA's internal notes, so a name with a leading underscore is really sent.
const args = formattedArgs({
  to: "user@example.com",
  payload: { subject: "Hello", body: "World" },
  _note: "for Alex Doe",
  reply_to: "",
});
eq(args.map((a) => a.key), ["to", "payload", "_note", "reply to"], "no argument is left out");
eq(argRows({ _note: "for Alex Doe" }), [["_note", "for Alex Doe"]], "one-line rows show it too");
eq(summarizeToolCall("service__post", { _note: "for Alex Doe" }), "for Alex Doe", "and the step summary");
eq(args[0].multiline, false, "short scalar single-line");
eq(args[1].multiline, true, "nested object multiline");
ok(args[1].value.includes('\n  "subject": "Hello"'), "nested object pretty-printed");

// 3. groupChatRows folds thoughts, tools, and recalls into one activity dropdown above the reply.
const chat: ChatItem[] = [
  { kind: "user", text: "Send the email", time: 1000 },
  { kind: "thought", text: "Checking connection first.", time: 1100 },
  {
    kind: "tool",
    text: "run_command",
    detail: "echo hi",
    args: { command: "echo hi", folder: "/tmp" },
    output: "hi",
    duration_ms: 340,
    status: "ok",
    time: 1200,
  },
  { kind: "agent", text: "Done.", task_id: "t1", outcome: "done", time: 1600 },
];
const rows = groupChatRows(chat);
eq(rows.length, 3, "user + activity dropdown + final reply");
ok(rows[1].kind === "activity", "middle row is activity dropdown");
if (rows[1].kind === "activity") {
  eq(rows[1].items.length, 2, "thought + tool grouped together");
  eq(rows[1].items[0].kind, "thought", "intermediate narration kept as thought");
  eq(rows[1].items[1].output, "hi", "tool output preserved");
}
ok(rows[2].kind === "one" && rows[2].item.kind === "agent" && rows[2].item.text === "Done.", "final reply stays standalone");

// 4. Legacy untagged intermediate narrations in stored chats also fold cleanly into activity.
const legacy: ChatItem[] = [
  { kind: "user", text: "Check mail", time: 100 },
  { kind: "agent", text: "Let me check that once more.", time: 200 },
  { kind: "tool", text: "mail__list", detail: "limit: 5", duration_ms: 500, status: "ok", time: 300 },
  { kind: "agent", text: "You have 3 items.", outcome: "done", time: 900 },
];
const legacyRows = groupChatRows(legacy);
eq(legacyRows.length, 3, "legacy chat grouped cleanly");
ok(legacyRows[1].kind === "activity", "legacy activity grouped");
if (legacyRows[1].kind === "activity") {
  eq(legacyRows[1].items[0].kind, "thought", "legacy pre-tool message folded as thought");
  eq(formatDuration(legacyRows[1].items[1].duration_ms), "500ms", "ms duration formatting");
}
eq(formatDuration(2450), "2.5s", "seconds duration formatting");

// 5. The "for this task" button names the folder the answer covers (ADR-0073).
eq(scopeLabel("task", "C:\\Work\\Notes"), "Allow C:\\Work\\Notes for this task", "task button names folder");

// 6. How a task ended comes with its last event (ADR-0075); older chats have no `end`.
const late = ending({ end: { kind: "time", why: "The time for this task is up." } });
eq(late, { end: { kind: "time", why: "The time for this task is up." } }, "the end is kept");
eq(ending({}), {}, "an older chat has none");
const answer: ChatItem = { kind: "agent", text: "Two rows.", outcome: "unsure", time: 1 };
ok(cutShort({ ...answer, ...late }), "a time limit cut the task short");
ok(cutShort({ ...answer, end: { kind: "steps", why: "" } }), "so did a step limit");
ok(!cutShort({ ...answer, end: { kind: "done", why: "" } }) && !cutShort(answer), "an answer did not");

console.log("transcript: all tests passed");
