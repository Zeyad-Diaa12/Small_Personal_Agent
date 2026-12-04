# ADR-0037: Long tasks, big input and a context meter

- **Status:** Accepted
- **Date:** 2026-12-04
- **Related:** extends [ADR-0028](0028-chat-compaction.md) (summaries) and
  [ADR-0034](0034-long-chat-recall.md) (rolling summaries, exact counts); [ADR-0016](0016-agent-loop-architecture.md)
  (hard budgets); [ADR-0029](0029-deferred-tools.md) (tool results replaced by newer reads)

## Context

Earlier chats are summarized (ADR-0028, ADR-0034), but **the running task never is**. Every step
adds the model's call and its result to the request. When it no longer fits, `fit` drops older
chats, then clips the task's largest results down to 400 characters, and then the task fails
with "That is more text than the model can hold at once". It fails the same way on a pasted text
bigger than the model's window.

A computer-use task easily takes 20–40 steps, and each window read or action report is
0.5–2 KB. A web page or a file part can be 12,000 characters. So a long task on an 8K or 16K
context can run out of room even though most of what it holds is old steps nobody needs word
for word.

The user wants long work never to fail for lack of room, big input to be readable, and to see
how full the model's memory is.

## Options considered

### Option A: have the model summarize the running task
- **Pros:** the best-written record of what happened.
- **Cons:** an extra model call in the middle of a task (seconds on a GPU, much longer on a
  CPU), and a small model may drop the one detail the next step needs.

### Option B: fold old steps in code, and keep big text aside (chosen)
- **Pros:** no extra model call; it keeps the newest steps word for word; it is predictable
  and testable.
- **Cons:** a folded step keeps only its first line or so; the model has to read again what it
  needs in full.

### Option C: a bigger context only
- **Pros:** no code.
- **Cons:** costs memory the user's hardware may not have (ADR-0003, ADR-0033), and only moves
  the limit.

## Decision

Option B.

### 1. Folding the running task

A **step** is the model's tool call with its results (and a screenshot shown with them).

- **When:** earlier chats are summarized first, at the chat's summary point. The running task
  is the work at hand, so it may use more: it is folded once it fills 90% of what the
  conversation may hold next to the tool definitions and the answer, and again whenever a
  request would not fit the window at all. Each fold goes down to 60%. Folding changes the start
  of the request, so the server has to read the rest again; one larger fold is cheaper than a
  small one on every step (the same reasoning as ADR-0028).
- **First:** the results of all but the two newest steps become a short digest: their start
  and their end (a status or a warning usually comes last), marked as folded.
- **Then, if still too big:** the oldest folded steps leave the conversation and become one
  line each under "Earlier steps of this task" at the end of the task's message, for example
  `- computer__click(label=Seven): Clicked [35] Button "Seven". Display is 7`. Down to the
  newest step if needed.
- **The lines stay small:** they may take a quarter of the fold's target. Past that, the
  oldest lines keep only their start and end, then collapse into one counting line
  (`- (12 earlier steps: read_sensor x12)`). Lines that report a problem (an error, a warning,
  "not found", a refusal) collapse last.
- **Never folded:** a skill the task loaded (its instructions must stay whole), and the user's
  message.
- Calls and their results always leave together, so no result is left without its call.
- The companion shows "Folded N earlier steps to save room" in the chat.

### 2. Big input, read in pieces

- **The size of a piece** follows the model's room: 30% of what a request may hold next to the
  system prompt and the tool definitions, between 2,000 and 12,000 characters (about 3,700 on
  an 8K context with every built-in tool, about 10,000 on 16K, 12,000 on 32K).
- **A pasted message or a tool result bigger than a piece** is kept aside in the chat's
  memory. The model gets the first piece and a note:
  `[Text 2: 48,210 characters; this is 1-6,000. Read on with read_more(ref=2, start=6000).]`
- **A pasted message** shows its start, its end (where a question about the text usually is),
  and up to two parts of the middle that share the most words with the end. A small model then
  often answers without reading on.
- **`read_more(ref, start, find)`** returns the next piece, or the piece where a word or phrase
  first appears. It is read-only and offered only while some text is kept aside. The system
  prompt says, in one line, that cut-short text is read on with `read_more` and is not a file.
- **What is kept aside:**
  - It is the same text the model would have read, already shielded and counted for the
    chat's taint (a page read earlier tainted the chat already).
  - It lives in the core's memory for the open chat only: switching chats or restarting the core
    drops it, and `read_more` then says so.
  - At most 8 texts and 4 MB; the oldest go first.
- The chat history keeps the first piece and the note, not the whole text.
- When a request must still be cut to fit, a result's closing note (how to read on) is kept.

### 3. The context meter

- After every model call the core sends `context.usage`:
  - `tokens`: the prompt's size, as the server counted it;
  - `window`: the context size;
  - `point`: where the chat is summarized.
- Opening a chat sends an estimate.
- The chat shows a small gauge: how full the model's memory is, and the summary point as a tick.
  It turns gold past the point.

### 4. What "never runs out of room" means

A task fails for size only when the fixed part of a request cannot fit:
- the system prompt;
- the tool definitions;
- the newest step;
- the first piece of the user's message.

On the contexts the app offers (8K, 16K, 32K) that leaves well over half of the window. Tests run a
40-step task with 2 KB results and a 60,000-character paste on an 8K context.

## Consequences

- Long tasks keep going: the model sees the newest steps whole and a line for each older one.
- Big pastes and pages no longer fail or get cut silently; the model reads them in pieces when
  it needs to.
- The user can see how full the model's memory is.
- A folded step's details are gone from the task; the model reads again if it needs them
  (another window read, `read_more`).
- **Revisit triggers:**
  - the suite shows tasks failing because a folded digest dropped what the next step needed (then
    Option A for computer-use steps);
  - a tool needs its pieces kept across chats.
