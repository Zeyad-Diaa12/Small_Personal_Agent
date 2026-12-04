# ADR-0028: Summarizing long chats

- **Status:** Accepted
- **Date:** 2026-12-02
- **Related:** builds on [ADR-0016](0016-agent-loop-architecture.md) (controller and budgets) and the
  context budget of the first preview ([ADR-0024](0024-first-preview-runtime.md)); chats
  are stored as described in [ADR-0018](0018-memory-design.md)

## Context

A chat is sent to the model as its history. With a 16k context and small models, a long chat
used to be handled only by dropping the oldest turns (and, before that, by a fixed cap of 24
messages). So SPA forgot what was said earlier without saying so. The user asked for long
chats to be summarized: "when the chat reaches about 7000 tokens, or a computed value". The
point should be adjustable within what the model allows.

## Options considered

### Option A: Summarize the older turns with the local model (chosen)

- Pros: keeps decisions, facts and open tasks; stays on the device; works with any model.
- Cons: one extra model call when it happens; a small model can merge or blur facts.

### Option B: Drop old turns only (the status quo)

- Cons: silently forgets.

### Option C: Retrieve old turns by search (embeddings)

- Cons: needs an embedding model and an index; much more machinery for the first preview.

## Decision

- **The compaction point** is `model.compact_at`, in tokens; 0 means automatic.
  - Automatic is 60% of what fits next to the tool definitions and the answer:
    `context − max_tokens − reserve − tools`. That is about 7k tokens at a 16k context.
  - A custom value is clamped to between 2,048 tokens and that ceiling, in the settings and
    again at run time.
- **When:** before each model call, the conversation is measured: the system prompt,
  history and current task, without the tool definitions, which the point already leaves room
  for. The token count is kept close to exact by learning the characters-per-token ratio from
  every reply's `usage.prompt_tokens`.
- **What is summarized:** past the point, everything before the last two user turns (plus any
  earlier summary) goes to the local model with a fixed summarizing prompt. The prompt treats
  the chat as data and asks for at most 200 words, at temperature 0, with up to 600 tokens.
  Cuts are made only where a user turn starts, so no tool result loses its call.
- **Where it lives:** the summary is folded into the system prompt; the Qwen and Gemma chat
  templates reject a second system message mid-history. In the saved history it is the first
  message, so it lasts across restarts and when a chat is reopened (`chats.db`).
- **What the user sees:**
  - an `agent.compacted` event (summary, tokens before and after), recorded with the chat;
  - a "summarized" divider in the transcript that opens to show the summary;
  - the full visible transcript, which is kept.
- **If summarizing fails,** the old behaviour applies: the oldest turns are dropped to fit.
  It is logged as `compaction_failed`.
- The message cap is now only a safety limit (200).

## Consequences

- Long chats keep their thread at a fixed cost: one extra model call each time the point is
  passed.
- Summaries are lossy. In testing, Qwen 3.5 4B kept the facts but once tied two unrelated
  ones together. The turns kept word for word cover the most recent context.
- One long task (many tool results in one turn) is not summarized. Its tool results are cut to
  fit instead, and computer-use snapshots are handled separately (ADR-0029).
- **Revisit triggers:**
  - summaries often lose facts the user needs (consider retrieval, option C);
  - models with much larger contexts make the extra call not worth it.

**Note (2026-12-02): keeping requests cheap to process.** llama-server keeps what it has read
and only reads what is new, as long as the request starts the same way. Measured on an RTX 4060
with Qwen 3.5 4B (Gemma 4 E4B behaves the same, with thinking on or off):

| Change from the previous request | Tokens read again |
|---|---|
| a turn appended at the end | 4 to 30 |
| an edit near the end of the system prompt | about 550 |
| an edit near the start (a time in the system prompt) | all of it (about 4,400) |

So SPA keeps the start of every request fixed:

- The system prompt says only the date. The exact time comes from `get_time`. Before, it changed
  every minute.
- The saved notes for a task travel in that task's message, not in the system prompt. The chat
  history keeps the plain message. Before, the notes changed the system prompt on every task, so
  each task read the whole chat again.
- When old turns must be dropped to fit, they are dropped down to 80% of the room, not just
  under it, so the following steps append again.
- A chat of more than 150 messages is summarized even if it still fits. Saved history is capped
  at 200 messages, cut back to 150 in one go.
- The token estimate is not corrected from requests that carry an image, whose size is only
  estimated.

In a five-task test chat, the tokens read again at the start of each new task fell from 176–831
to 119–222. They now depend on the last task only, not on the length of the chat.

**Note (2026-12-02): the skill list.** The list of turned-on skills
([ADR-0032](0032-skills.md)) sits at the very end of the system prompt, after the computer-use
text, so turning a skill on or off makes the server read again only what follows it. The skill
tools are one fixed set offered while any skill is on, never one tool per skill. A summary ends
with the names of the skills the chat used.

## Note (2026-12-03)

[ADR-0034](0034-long-chat-recall.md) extends this decision: summaries are updated rather than redone, token counts come from the model's tokenizer, and summarized messages stay reachable through on-device recall. The compaction point, cuts and divider described here are unchanged.

**Note (2026-12-04): the running task (ADR-0037).** Summaries cover earlier chats only. A long running task is folded step by step instead, and text too big for a request is kept aside and read in pieces with `read_more`.
