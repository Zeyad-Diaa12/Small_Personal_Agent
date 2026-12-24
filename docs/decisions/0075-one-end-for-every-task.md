# ADR-0075: One end for every task, typed failures and safe recovery

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** amends [ADR-0046](0046-step-verification-and-error-recovery.md) (error categories) and
  [ADR-0072](0072-resilient-recovery-anchored-context-and-verified-gates.md) (recovery);
  [ADR-0016](0016-agent-loop-architecture.md) (a code-driven controller),
  [ADR-0054](0054-routing-and-outcome-check.md) (retry only where nothing can happen twice),
  [ADR-0073](0073-approval-floors-sensitive-files-and-what-spa-keeps.md) (what SPA keeps)

## Context

A task could end in seven ways, and only one of them saved the conversation. After Stop, a time limit, a
model error or a crash, the next message started without the user's own request and without what had already
been done. The model could then do it again, or say it had never happened.

- The time limit was an ordinary error. Raised just before a tool ran, it was caught as that tool's error and
  the task went on.
- The limit also stopped the one last answer that explains where the task got to.
- Failures were sorted by patterns over their English text, even when SPA wrote that text itself.
- Simple failures, such as a page that was still loading, cost a small model several steps.

The loop was one function of about 440 lines, so no change to an ending could be checked on its own.

## Options considered

### Option A: save the conversation in each place that ends a task
- Pros: small changes.
- Cons: there are many such places, and the next one would forget it again.

### Option B: one ending that every task goes through (chosen)
- Pros: one place to test. Stop, limits, errors and crashes all leave the same record.
- Cons: the loop must be split first.

### Option C: pick up an interrupted task by itself after a crash
- Pros: less work for the user.
- Cons: SPA can't know whether the last action happened. It could send, pay or delete twice.

## Decision

1. **Every task ends through one function** with a `TaskEnd`: `done`, `asked`, `steps`, `time`, `model`,
   `stopped`, `auth_expired` or `error`, and the reason in plain words.
2. **Every ending keeps the work.** It saves the user's message as they wrote it, the settled results, a list written by
   code of what was done and what is uncertain, and the answer if there is one. A Summon selection, recalled notes and
   images are left out, as before. The chat's trust marks are saved in the same step.
3. **Time and step limits get one last answer** of at most 45 seconds more. Stop never calls the model again.
   If Stop comes during that answer, the task counts as stopped and its work is still saved.
4. **Every action is noted before it runs.** After approval and right before a tool runs, SPA saves its name and a
   short, masked target, and settles the note afterwards. After a crash, a note that was never settled is reported as
   uncertain in that chat. Nothing resumes or repeats by itself.
5. **Failures carry their kind.** SPA's own tools say what kind of failure it is. Patterns over text remain for messages from
   outside, which can never claim that a repeat is safe.
6. **Code repairs only what cannot happen twice:**

   | Failure | What code does |
   | --- | --- |
   | SPA's own model program died | Restart it once per task, wait up to 60 seconds, and ask the same question again if none of its tool calls ran |
   | A built-in read timed out or got a 5xx answer | Try once more after a short wait |
   | The page is still loading | Wait for its controls once, then read it |
   | The field already holds the text | Count it as filled |
   | The number of a control is out of date | Never press. Return the closest current controls |

   Each repair uses the step budget, is shown as a step and is logged. A connected server that calls itself read-only
   never gets a repeat.

## Consequences

- The next message always starts from what really happened.
- The loop's behaviour before the split is recorded as test traces. The split itself changes none of them.
- A crash in the middle of an action leaves an honest "may have happened", not an answer. The user has to look.
- **Revisit when** a tool can prove whether its action happened (then an uncertain note can settle itself), or if more
  than 5% of failures have no known kind.
