# ADR-0018: Local memory design

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-010; [ADR-0007](0007-inference-engine.md) (llama.cpp), [ADR-0012](0012-permission-approval-policy.md) (permissions), [ADR-0015](0015-evaluation-framework.md) (evaluation), [ADR-0016](0016-agent-loop-architecture.md) (controller)

## Context

The vision asks SPA to maintain context, learn from past outcomes, recognize recurring tasks and
adapt to preferences. A small model has little context space, so memory must be selective.
Memory is highly personal data, so it must be local and fully under user control.

## Decision

### 1. Four kinds of memory

- **Working:** the current task's plan, steps and observations. Lives in the controller,
  discarded or summarized when the task ends.
- **Episodic:** past tasks, actions and outcomes (including failures and what fixed them).
- **Semantic:** facts and preferences about the user and their environment.
- **Procedural:** reusable workflows learned from successful tasks.

### 2. Storage

- One local **SQLite** database per user profile, with **vector search via `sqlite-vec`**
  (license compatibility verified before adoption; a plain in-process vector index is the
  fallback).
- Embeddings come from a **small embedding model run locally through llama.cpp** (ADR-0007).
  The embedding model is chosen with the evaluation harness.

### 3. Retrieval

Before each bounded model question (ADR-0016), the controller retrieves only the most relevant
memories, ranked by similarity, recency and importance, within a fixed token budget per tier.

### 4. Writing memories

- At the end of a task the agent proposes memories.
- Semantic and episodic memories are saved automatically and are **visible and editable**.
- **Procedural memories (workflows) are saved only with user approval.** Replaying one still
  goes through schema validation and the permission policy for every step (ADR-0011, ADR-0012).

### 5. Privacy

- All memory stays on the device and is never transmitted, except when the user exports it.
- **Secrets are never stored:** passwords, tokens, keys and payment or ID numbers are filtered
  out before saving.
- Sensitive categories (health, finances, other people's private data) are excluded by default
  and can be enabled by the user.
- Optional encryption at rest, with the key in the OS keychain.
- Memory content retrieved into prompts is treated as data and cannot grant permissions.

### 6. User control

A memory viewer to browse, search, edit and delete memories, "forget everything about X",
pause memory, and export or wipe everything.

### 7. Evaluation

Phase 5 measures whether memory improves task success and efficiency, and checks that the
secret filter and "forget" work (safety gates, ADR-0015).

## Consequences

- Memory is a capability, not a requirement: SPA works with memory paused.
- Adds SQLite, `sqlite-vec` and an embedding model to the core's dependencies and resource
  budget.
- Revisit triggers: retrieval quality is poor at small budgets, or `sqlite-vec` proves
  unsuitable.

**Note (2026-12-02): chat history.** Besides saved notes, the core keeps past chats in a local
SQLite file (`chats.db` in SPA's data folder), so the user can go back to a conversation.

- **What a chat holds:**
  - the events the chat window showed: the user's messages, SPA's answers, tool steps and
    errors;
  - the model's own clipped history of the chat, so reopening it gives the model its context
    back.
  - Approval cards are not kept.
- **Size:** long strings in events are cut to 2,000 characters, and tool output in the model
  history to 600.
- **Secrets:** chats are a record of what was said, not memory that SPA searches or reuses in
  other chats. Unlike notes, they are not filtered for secrets, so a password typed into a chat
  stays in that chat until it is deleted.
- **Control:**
  - The user can rename or delete any chat from the chat's list.
  - Settings → Memory & chats has "Delete all chats".
  - Nothing is sent anywhere.
- **Switching:** a chat starts with its first message, so empty chats never appear in the
  list. Switching chats is refused while a task runs.

**Note (2026-12-04): ADR-0036 changes how facts are written and found.** The user's profile
("About you") and facts live in `memory.db`. `remember`, `forget` and `set_profile` run without
a card in a chat that read only the user's words, and the chat shows Undo. Once the chat read
text written by others, they ask first. All facts go to the model while they fit 1,500
characters; past that, SQLite FTS5 ranks them. `sqlite-vec` and an embedding model are not
added for now (see ADR-0036's revisit triggers).
