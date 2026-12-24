# ADR-0073: Approval floors, sensitive files and what SPA keeps

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** maintainer
- **Related:** [ADR-0045](0045-undo-and-task-report.md), [ADR-0055](0055-unseen-addresses.md),
  [ADR-0065](0065-automation-authoring-and-scheduled-tasks.md), [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md),
  [ADR-0072](0072-resilient-recovery-anchored-context-and-verified-gates.md)
- **Amends:** ADR-0012 (sensitive files, reads outside the allowed folders, audit log contents and
  retention), ADR-0041 (reads in Auto mode), ADR-0051 (what `Never ask` covers), ADR-0057 (which
  reads mark a chat)

## Context

ADR-0051 let the user set any tool to `Never ask`, high-risk tools included. A review on 2026-12-22
found four places where the policy gives less protection than the settings and docs suggest:

1. `Never ask` is decided before the rules for payments, running code and startup files, so it
   removes them too.
2. Several tools do not mark the chat when they return outside text or the user's own data. Rules
   that depend on those marks then have nothing to act on. A model also reads tool descriptions,
   past lessons and skills before any tool runs, so "this chat is clean" can never be proven.
3. The list of credential files is short, and reads outside the allowed folders do not ask.
4. The activity log and chat store keep tool text, without rotation, a time limit or a way to clear.

Constraints: no new dependency, no extra model calls, approvals stay rare for ordinary work
(ADR-0041), and the rules stay in one ordered table (ADR-0025).

## Options considered

### Option A — Keep `Never ask` for everything and warn more strongly
- Pros: nothing changes for users who chose it.
- Cons: one planted text is enough to run code or pay. A warning is read once.

### Option B — `Never ask` for code only while SPA can prove the chat is clean
- Pros: keeps most of today's convenience.
- Cons: needs the origin of every text the model sees, including tool descriptions, lessons and
  skills. That is a large change, and a single gap brings the problem back.

### Option C — Floors that no setting removes (chosen)
- Pros: simple, testable as a table, independent of marking.
- Cons: users who set `run_command` to `Never ask` get a card again.

## Decision

Option C.

**Floors.**
1. Payments, running code or programs, and writes to places that run on their own later always ask,
   once per call, in both modes and under every per-tool setting. Settings shows "Always asks" with
   the reason instead of a choice.
2. `Never ask` covers deleting or overwriting only when the old file goes to the Recycle Bin and the
   chat has not read outside text.
3. After outside text, `Never ask` does not cover an address nobody gave (ADR-0055) or an app's
   Send, Delete or Pay (ADR-0066). It is never stricter than the default for the same mode: in Auto
   mode an app's Send still runs unless the user's own data could go with it (ADR-0041).
4. A risk set in Settings can raise a tool's risk. It cannot take a tool that is destructive by
   nature below `destructive`.
5. A connected server's tool has an unknown risk until the user sets one, so floor 2 covers it only
   once it is marked destructive. SPA does not guess from a server's own description.

**Marks.** Command output and skill script output count as outside text and as the user's own data.
Moving a file counts as reading it. "This chat read a file" is saved with the chat, and an unknown
value counts as yes. The approval card and the approved-action digest cover every argument that is
sent to a connected server.

**Files.**
- Credential stores, key files, password vaults and browser profiles are refused.
- Project files that often hold keys (`.env`, `.npmrc`, `.pem` and similar) ask every time, under
  every setting.
- Reading outside the allowed folders asks once per folder per task, also in Auto mode and under
  `Never ask`. The answer covers subfolders. A drive root, the home folder and system folders can
  only be answered per call. A file the user typed or attached is allowed, that file only.
- Path rules run on what the model wrote before a tool opens anything, and again on every file the
  tool then finds.

**SPA's own windows.** Computer use never reads or controls SPA's windows, so settings, approval
cards and chats are only the user's to press. A name or a process that also fits one of them, or a
private window (ADR-0017), is refused, and the model gives the window's number instead. A picture of
the whole screen may still show SPA's windows: the character is nearly always there and the user
asks from the chat, so refusing would stop every picture.

**What SPA keeps.**
- The log keeps what was decided, the size, status, failure kind and a short hash. It does not keep
  text returned by files, the clipboard, commands, pages or connected tools, nor long text sent as an
  argument. The first line of an error SPA wrote itself stays, scrubbed.
- One scrubber masks key shapes in the log, chat events, saved history and lessons.
- The log rotates at 5 MB with 4 files and is deleted after 30 days. The user can choose 7, 30, 90 or
  no limit, and can clear it.
- Old logs and chats are scrubbed once on upgrade. Undo records are left unchanged.

## Consequences

- Easier: the promise "SPA never pays or runs code without you" holds in every setting, and it is
  tested as a table.
- Harder: automated use of `run_command` now needs a click per call. Approved routines keep their
  own path (ADR-0061, ADR-0064), because the user approved those exact steps.
- Studying past failures relies on failure kinds and error lines, not on full results.
- **Revisit when:** SPA tracks the origin of every text the model reads, which would allow option B,
  or when measured approval counts show that outside reads ask too often.
