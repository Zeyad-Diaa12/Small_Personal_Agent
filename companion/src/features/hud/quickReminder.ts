// Pure parser for Summon HUD quick-action reminder chips (ADR-0059, plan §3).
// Never guesses "+30 minutes" for unclear or partial dates, and never copies raw
// selection text into a persisted reminder title.

export type ParsedQuickReminder =
  | { kind: "in"; minutes: number; summary: string }
  | { kind: "every"; minutes: number; summary: string }
  | { kind: "date"; iso: string; localInput: string; summary: string }
  | { kind: "clarify"; reason: string; suggestedLocalInput: string };

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

export function toLocalDateTimeInput(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function parseClock(hourRaw: string, minRaw: string | undefined, meridiem: string | undefined): [number, number] | null {
  let h = Number(hourRaw);
  const m = minRaw ? Number(minRaw) : 0;
  if (!Number.isInteger(h) || !Number.isInteger(m) || m < 0 || m > 59) return null;
  if (meridiem) {
    const mer = meridiem.toLowerCase();
    if (h < 1 || h > 12) return null;
    if (mer === "pm" && h < 12) h += 12;
    if (mer === "am" && h === 12) h = 0;
  } else if (h < 0 || h > 23) {
    return null;
  }
  return [h, m];
}

export function parseQuickReminder(raw: string, now = new Date()): ParsedQuickReminder {
  const text = raw.trim();

  // 1. Explicit relative delay: "in 15 min", "in 2 hours"
  const rel = text.match(/\bin\s+(\d+)\s*(min(?:ute)?s?|h(?:ou)?rs?)\b/i);
  if (rel) {
    const n = Number(rel[1]);
    if (Number.isFinite(n) && n >= 1) {
      const minutes = rel[2].toLowerCase().startsWith("h") ? n * 60 : n;
      return {
        kind: "in",
        minutes,
        summary: `In ${minutes} ${minutes === 1 ? "minute" : "minutes"}`,
      };
    }
  }

  // 2. Explicit repeating interval: "every 30 minutes", "every 2 hours"
  const rep = text.match(/\bevery\s+(\d+)\s*(min(?:ute)?s?|h(?:ou)?rs?)\b/i);
  if (rep) {
    const n = Number(rep[1]);
    if (Number.isFinite(n) && n >= 1) {
      const minutes = rep[2].toLowerCase().startsWith("h") ? n * 60 : n;
      return {
        kind: "every",
        minutes,
        summary: `Every ${minutes} ${minutes === 1 ? "minute" : "minutes"}`,
      };
    }
  }

  // 3. Explicit ISO date + time: "2026-12-20 14:30" or "2026-12-20T14:30"
  const isoDateTime = text.match(/\b(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})\b/);
  if (isoDateTime) {
    const [, y, mo, da, hh, mm] = isoDateTime;
    const candidate = new Date(Number(y), Number(mo) - 1, Number(da), Number(hh), Number(mm), 0, 0);
    if (
      !Number.isNaN(candidate.getTime()) &&
      candidate.getFullYear() === Number(y) &&
      candidate.getMonth() === Number(mo) - 1 &&
      candidate.getDate() === Number(da)
    ) {
      if (candidate.getTime() > now.getTime()) {
        return {
          kind: "date",
          iso: candidate.toISOString(),
          localInput: toLocalDateTimeInput(candidate),
          summary: candidate.toLocaleString(),
        };
      }
      return {
        kind: "clarify",
        reason: "That date and time has already passed. Pick a time ahead.",
        suggestedLocalInput: "",
      };
    }
  }

  // 4. Explicit "today at HH:MM" or "tomorrow at HH:MM"
  const dayTime = text.match(/\b(today|tomorrow)\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b/i);
  if (dayTime) {
    const clock = parseClock(dayTime[2], dayTime[3], dayTime[4]);
    if (clock) {
      const candidate = new Date(now.getFullYear(), now.getMonth(), now.getDate(), clock[0], clock[1], 0, 0);
      if (dayTime[1].toLowerCase() === "tomorrow") {
        candidate.setDate(candidate.getDate() + 1);
      }
      if (candidate.getTime() > now.getTime()) {
        return {
          kind: "date",
          iso: candidate.toISOString(),
          localInput: toLocalDateTimeInput(candidate),
          summary: candidate.toLocaleString(),
        };
      }
      return {
        kind: "clarify",
        reason: "That time today has already passed. Pick the exact date and time.",
        suggestedLocalInput: "",
      };
    }
  }

  // 5. Partial ISO date without time -> ask user to pick the time instead of guessing.
  const dateOnly = text.match(/\b(\d{4})-(\d{2})-(\d{2})\b/);
  if (dateOnly) {
    const [, y, mo, da] = dateOnly;
    const d = new Date(Number(y), Number(mo) - 1, Number(da), 9, 0, 0, 0);
    const valid =
      !Number.isNaN(d.getTime()) &&
      d.getFullYear() === Number(y) &&
      d.getMonth() === Number(mo) - 1 &&
      d.getDate() === Number(da);
    return {
      kind: "clarify",
      reason: "This mentions a date without a time. Confirm the date and time below.",
      suggestedLocalInput: valid ? toLocalDateTimeInput(d) : "",
    };
  }

  // 6. Anything else ("tomorrow", "Monday", "at 3", etc.): ask the user — never guess +30 min!
  return {
    kind: "clarify",
    reason: "Pick the exact date and time for this reminder.",
    suggestedLocalInput: "",
  };
}

/** Build a safe reminder watch name without copying raw (potentially sensitive) selected text. */
export function safeReminderTitle(whenLabel: string): string {
  const clean = whenLabel.trim();
  return clean ? `Reminder (${clean})`.slice(0, 80) : "Reminder";
}
