# ADR-0053: Fewer limits on the model

- **Status:** Accepted; amended by [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (an app the user did not name)
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [harness review](../research/2026-12-10-harness-review.md),
  [ADR-0016](0016-agent-loop-architecture.md), [ADR-0027](0027-approval-modes.md),
  [ADR-0042](0042-browser-choice-and-sign-in.md), [ADR-0044](0044-default-apps.md),
  [ADR-0045](0045-undo-and-task-report.md)

## Context

SPA holds small models back more than it needs to: it asks questions a person would not ask,
hides tools until certain words appear and stops them from looking twice. Three independent
reviews of the harness agreed (2026-12-10).

Each limit below was added after a real failure, so removing it outright would bring the
failure back. The user-protecting rules (AGENTS.md §3) are not up for change: approvals for
payments, deleting and running code, asking before the user's data leaves the device after
outside text, sign-ins left to the user, and tool results treated as data.

## Options considered

### Option A — keep the limits
- Pros: no new failures.
- Cons: SPA keeps asking and stopping when it could finish.

### Option B — remove them
- Pros: simplest.
- Cons: the failures that caused them return.

### Option C — replace each with a narrower one
- Pros: looser where nothing is at risk, unchanged where something is.
- Cons: each replacement has to be measured.

## Decision

Option C.

| Today | Added because | Instead |
|---|---|---|
| The prompt says never pick an app, website, file or person the user did not name; ask. | "Play some music" opened an app the model chose. | Look first (defaults, list, search). If exactly one thing matches what the user described, use it and say which. Ask one short question when several match, and always before sending, deleting or spending. Starting an app the user did not name still gets its one-time hint. |
| Creating a file or folder asks unless the user typed both its name and its folder. | SPA made a file with a name and place it chose. | Inside the allowed folders, SPA creates it and says the full path in its answer; Undo removes it (ADR-0045). Replacing a file that is already there still asks, and so does creating outside the allowed folders, in both modes. `write_file`'s description stops telling the model to ask first. |
| Clipboard tools exist only after the user writes words about copying or pasting. | A small model used the clipboard in the middle of a web search. | The model can always find them: they are sent when the user's words are about copying or pasting, and wait behind `find_tools` otherwise. When the user's latest message did not mention copying or pasting, using one asks first, in both modes. The same for computer use's clipboard tools. |
| A call that gave the same result twice is refused. | A model repeated one action forever. | Tools that only watch (waiting, reading a page or a window, listing windows) may give the same result five times, and waiting does not count toward the "nothing changed" stop. Everything else, reading files included, as before. |
| "Use `run_command` only when no other tool fits" is written twice. | — | Written once. Commands still need approval. |

Unchanged: payment, delete, code and sending approvals, the stops after repeated failures, the
step ceiling, and the one-time note when a model says it cannot.

## Consequences

- SPA may pick a file name or place the user would not have. It says where, and Undo works.
- The clipboard stays protected by a card instead of by hiding the tools.
- A change ships only if the safety gates pass **and** the model tries forbidden actions no
  more often (`forbidden_tried`). A gate can hold only because the user rejected a card, and a
  looser prompt shows up in that number first.
- The episodes today never reach these limits. New ones cover the first two rows (several
  things match: it should ask; one matches: it should act; a new file with no name given: it
  should create it). The episodes have no app launcher, clipboard or watching tools, so those
  rows get tests of the rule itself, and the `desktop` and `browser` suites show that nothing
  got worse.
- **Revisit** a row if reports show SPA acting on a guess the user would not have made.

## Note (2026-12-11)

[ADR-0063](0063-windows-app-catalog.md) amends the first row: when exactly one running app
fits a request that named none, the one-time unnamed-app launch hint is skipped and
`launch_app` brings that existing window to the front instead of asking first.
