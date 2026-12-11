# ADR-0058: Model standby when idle, and one arbiter for the model

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [ADR-0018](0018-memory-design.md), [ADR-0024](0024-first-preview-runtime.md),
  [ADR-0033](0033-hardware-aware-performance.md),
  [ADR-0047](0047-post-task-reflection-and-memory-evolution.md),
  [ADR-0056](0056-adaptive-effort.md), [ADR-0060](0060-proactive-watches-and-inbox.md)
- **Amends:** ADR-0024 (llama-server is no longer kept loaded for the whole session),
  ADR-0033 (an idle memory budget), ADR-0047 (reflection waits for its turn on the model)

## Context

SPA keeps llama-server and its model loaded from start to quit: 1.5–6 GB of RAM or VRAM held
while the user is not using SPA at all. Principle 7 (resource efficiency) and the target of
modest hardware say an idle assistant should cost little.

Several parts now want the one local model: the chat (the user waits), watches and digests
(ADR-0060, nobody waits), and post-task reflection (ADR-0047, background). llama-server runs one
slot. Today these calls can collide, and a background summary can delay the user's next reply.

## Options considered

### Option A — keep the model loaded (today)
- Pros: instant replies.
- Cons: gigabytes held all day; contradicts principle 7.

### Option B — unload after an idle time, reload on demand, with one arbiter
- Pros: idle cost drops to the core process; the user's task always goes first.
- Cons: the first reply after standby waits for the load (seconds on an SSD).

### Option C — a second, smaller model for background work
- Pros: background never blocks the chat.
- Cons: more memory, not less; a second model to measure.

## Decision

Option B.

1. **`ModelLifecycle`** (`runtime/lifecycle.py`) watches use. After `idle_unload_minutes`
   (default 15; 0 = stay loaded) without a request, it stops llama-server and reports a
   `standby` status with its reason (idle, user). The next request loads it again and waits for
   it to be healthy. Unloading never happens while a request holds the model.
2. **Idle budget:** with the model in standby, SPA's own processes (core plus companion) stay
   **under 200 MB** of memory. The resource snapshot reports the core's and llama-server's
   memory and, where Windows reports it, VRAM.
3. **`InferenceArbiter`**: every model call takes a lease with a priority:
   **P0** the user's task and anything they wait on, **P1** proactive work (ADR-0060),
   **P2** learning and reflection (ADR-0047). P0 goes first; a lower lease is asked to stop at
   its next safe point (its preempt event) when P0 arrives, and P1/P2 work never wakes a model in
   standby on its own unless its job says so.
4. **SQLite in WAL mode** for every SPA database (chats, memory, watches), so background writers
   never block the chat's reads.

## Consequences

- An idle SPA costs little; the first message after standby is slower, and the companion shows
  the model loading as a real state.
- Background work may be delayed or dropped for the user's task; it must be written to resume.
- Stepping up to a larger model (ADR-0056 rung 2) becomes possible through the lifecycle.
- **Revisit** if reload times make standby feel broken on T1 hardware, or if the 200 MB budget
  cannot be met.
