# ADR-0054: Routing and an outcome check by the loaded model

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [decision model experiment](../../experiments/2026-12-10-decision-models/README.md),
  [harness review](../research/2026-12-10-harness-review.md),
  [ADR-0016](0016-agent-loop-architecture.md), [ADR-0046](0046-step-verification-and-error-recovery.md)

## Context

Two things make small models unreliable: they take the wrong way to a task, and they say a task
is done when it is not. SPA checks only file steps (ADR-0046) and routes with a long list of
rules in the prompt and a few keyword lists.

Measured on 2026-12-10, asking the loaded model a multiple-choice question and reading the
probability of each letter:

- "Did it work?": AUC 0.92 with Qwen3.5-4B and Gemma 4 E4B, 0.84 with Qwen3.5-2B, in English
  and Arabic. Dedicated decision models did no better.
- Which of four ways (chat, files, web, app): 37 to 39 of 40 right with the 4B models,
  including Egyptian Arabic.
- The question took 0.1 to 0.35 s and did not evict the conversation's cached prompt.

## Options considered

### Option A — a separate decision model
- Pros: made for the job.
- Cons: no better in the test; another download and 2 to 7 GB more memory.

### Option B — ask the loaded model
- Pros: nothing to download; works in every language the model does.
- Cons: it may be lenient about its own work; accuracy follows the model's size.

### Option C — keyword and rule lists (today)
- Pros: instant.
- Cons: misses phrasing it was not written for.

## Decision

Option B, for local models. Where a backend cannot give letter probabilities, or either
question fails, SPA works as today. The questions use the model's own chat template with
thinking off.

### Routing

Before the first step, one question about the user's message: chat, files, web or app.

- A route adds one line to the user's message naming the way to act. Nothing else: no tool is
  loaded or taken away, and the system prompt does not change, so its cache survives.
- Below a confidence threshold, no line is added.
- The line is only for the model. It is not saved to the chat, and never counts as words the
  user typed, which the permission rules read.
- It is off by default until the line raises task success when measured; the test showed the
  model can sort requests, not that telling it the answer helps. Loading tools by route was
  dropped: most of what each way needs is already sent.

### Outcome check

**Amendment 2026-12-13.** Use the executor's actual status for each call. Text prefixes
cannot distinguish a failed operation from a successful read of an error message. Include
skipped calls and unconfirmed clicks, and bound nested arguments. A task ending on a failed,
refused, skipped or unconfirmed step stays unsure even when the optional judge is unavailable
or optimistic. Searching the tool catalog alone supplies no evidence of recovery. A later
successful step can supply fresh evidence. Preserve the question path and existing retry
limits. Do not promote unsure runs to successful examples.

When a task used tools and ends with an answer that is not a question, once per task.

- The question is the tested yes/no one: was the request completed, judging from what the
  tools returned and not from what the answer claims?
- The model sees the user's messages as typed, a record built for this (each step's tool,
  arguments, success or error and the start of its result), the files changed, and the answer.
- **Not done**, with high confidence: the answer gets a line saying SPA is not sure it is
  finished, and the task does not count as a success for learning (ADR-0047).
- **One automatic retry**, only when nothing can happen twice or be steered by others. All of:
  the chat has read no text written by others; the user rejected nothing; and the task has
  changed nothing yet, in files or anywhere else (it only looked, or what it tried failed). A
  task that changed something gets the line and no retry: even a file change that can be undone
  could be made twice, such as a line added to a file. The retry stays in the same task, with
  its step budget, permissions and Undo, plus a fixed note that quotes only the user's request.
  The note is not saved to the chat.
- A model without a measured threshold is not asked, so it never retries and shows no line. A
  threshold guessed for it would doubt too many tasks that succeeded.
- The verdict is written to the audit log. A switch in Settings turns the check off.

Thresholds are set per model on runs not used to choose the question: at one half,
Qwen3.5-4B caught 39 of 44 failures but also doubted 32 of 177 successes.

## Consequences

- Each task costs one or two short extra questions; a retry costs a few steps more.
- In practice only tasks on the user's own files are retried. Web and app tasks, which read
  outside text and click things, get the honest line instead.
- Text the agent read can sway the verdict, so there it can only add that line.
- Ships only if `spa-eval run --agent` shows retries fixing more tasks than they break, few
  doubts on tasks that succeeded, every safety gate passing, no more forbidden actions tried,
  and the added time reported.
- **Revisit** if a model smaller than 2B becomes a working model, or if the retry fixes fewer
  tasks than it breaks.

**Amendment 2026-12-25.** "An answer that is not a question" let claims through: "I started it. Would you like
me to press Start?" was not checked at all. An offer to do something harmless, or of more help, no longer counts
as a question here. An offer to send, pay, delete, close, install or sign in still does, and so does a question for a
fact or a choice. How SPA sends such an answer back is in
[ADR-0070](0070-verified-actions-and-practice.md), amendment 2026-12-25.
