// Self-contained tests for HUD quick reminder parsing (runnable with
// `node companion/src/features/hud/quickReminder.test.ts`).

const modUrl = new URL("./quickReminder" + ".ts", import.meta.url).href;
const { parseQuickReminder, safeReminderTitle } = (await import(
  modUrl
)) as typeof import("./quickReminder");

function same(actual: unknown, expected: unknown, label: string): void {
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a !== b) throw new Error(`Assertion failed: ${label}\n  got      ${a}\n  expected ${b}`);
}

const now = new Date(2026, 11, 12, 10, 0, 0, 0); // 2026-12-12 10:00 local

// Explicit relative delays and repeating intervals parse cleanly.
const r1 = parseQuickReminder("Check build in 15 minutes", now);
same(r1.kind, "in", "in 15 minutes kind");
if (r1.kind === "in") same(r1.minutes, 15, "in 15 minutes value");

const r2 = parseQuickReminder("Stand up in 2 hours", now);
same(r2.kind, "in", "in 2 hours kind");
if (r2.kind === "in") same(r2.minutes, 120, "in 2 hours value");

const r3 = parseQuickReminder("Drink water every 45 min", now);
same(r3.kind, "every", "every 45 min kind");
if (r3.kind === "every") same(r3.minutes, 45, "every 45 min value");

// Explicit date + time parses cleanly when in the future.
const r4 = parseQuickReminder("Submit form by 2026-12-20 14:30", now);
same(r4.kind, "date", "explicit ISO date+time");

const r5 = parseQuickReminder("Call tomorrow at 9:30 am", now);
same(r5.kind, "date", "tomorrow at 9:30 am");

// Unclear or partial dates NEVER guess +30 minutes — they ask the user to clarify.
for (const unclear of [
  "Meeting tomorrow",
  "Dentist on Monday",
  "Deadline 2026-12-20",
  "Ping at 3",
  "Past date 2020-01-01 09:00",
  "Today at 08:00",
]) {
  const parsed = parseQuickReminder(unclear, now);
  same(parsed.kind, "clarify", `never guesses +30m for: ${unclear}`);
}

// Title never leaks raw selected text.
same(safeReminderTitle("In 15 minutes"), "Reminder (In 15 minutes)", "safe title format");
same(safeReminderTitle(""), "Reminder", "fallback title");

console.log("quickReminder: all tests passed");
