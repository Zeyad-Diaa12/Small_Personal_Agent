# ADR-0056: Adaptive effort: code decides when the model thinks harder

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [ADR-0007](0007-inference-engine.md), [ADR-0013](0013-agent-event-contract.md),
  [ADR-0016](0016-agent-loop-architecture.md), [ADR-0033](0033-hardware-aware-performance.md),
  [ADR-0046](0046-step-verification-and-error-recovery.md),
  [ADR-0054](0054-routing-and-outcome-check.md), [ADR-0058](0058-model-standby-and-inference-arbiter.md)
- **Amends:** ADR-0013 (new events), ADR-0016 (a bounded, code-made effort decision per step)

## Context

Qwen3.5 and Gemma 4 can "think" before they answer. Thinking on every step makes a 2B–9B model
several times slower and can use up the reply's room before the answer starts. Thinking never
makes a simple step worse in theory, but in practice it costs time on every step for little
gain. On a hard step, after a failure, it can help. Today llama-server starts with thinking on
or off for the whole session (`--reasoning`), and SPA has no way to ask for it per reply.

ADR-0016 keeps the controller in charge: the model makes bounded choices, and code sets the
budgets. Whether to think is a budget.

## Options considered

### Option A — thinking always on, or always off
- Pros: nothing new.
- Cons: always on is slow and cuts answers off; always off never gets the help on a hard step.

### Option B — the model asks to think
- Pros: no rules to tune.
- Cons: small models misjudge their own difficulty; a new way for injected text to waste the
  budget.

### Option C — a ladder driven by events the loop already sees
Code raises effort after a concrete signal and lowers it after a verified step.
- Pros: deterministic and testable; costs nothing on steps that go well; per-model and
  per-surface measurements decide whether thinking is used at all.
- Cons: needs a measured profile per model before it does anything in Auto.

## Decision

Option C.

1. **Per-request thinking in `spa-model`.** `GenerationConfig` gains `thinking: bool | None`
   (None = leave the server alone, nothing is sent) and `reasoning_budget: int | None` (extra
   tokens a thinking reply may spend, on top of `max_tokens`). `Usage` gains
   `reasoning_tokens`. A backend that can switch thinking per request says so with
   `supports_thinking`. The `ModelBackend` protocol does not change; callers read the attribute
   with a default of False.
2. **`OpenAICompatBackend`** sends `chat_template_kwargs.enable_thinking` only when `thinking` is
   not None, merged with any template switches already configured. It sends it to a server on
   this computer only, unless `remote_thinking` says a remote one understands it. The reasoning
   budget is not sent as its own field: no llama-server request field for it was verified, so it
   only widens `max_tokens` while thinking. Thinking left in the answer (`<think>…</think>`, a
   block cut off at the limit, or the end of one opened by the template) is removed, and
   `reasoning_content` is never copied into the answer. Thinking tokens are taken from
   `usage.completion_tokens_details.reasoning_tokens`, or estimated from what was removed.
   **The thinking text never reaches a caller**, the audit log or events.
3. **The ladder (`agent/effort.py`)** is a pure agent-layer module; the composition root hands it
   the model's profile, so the agent never imports the runtime (ADR-0025).
   - **Rungs:** 0 as usual; 1 thinks; 2 also names a larger model to step up to. Rung 2 is only
     offered when the caller can swap models, which ADR-0058's lifecycle will provide; until then
     the ladder stops at rung 1.
   - **Triggers** (one raise per step): `verify_failed` (ADR-0046), `recovery_error`,
     `loop_nudge`, `invalid_twice` (two malformed calls in a row), `outcome_retry` (ADR-0054)
     and `read_others_text` (the chat just read text written by others).
   - **Step down** one rung after a step whose calls all worked and checked out.
   - **Per surface:** "tools" or "screen" (an app window or web page). Auto thinks only where
     the profile says thinking was measured to help on that surface.
   - **Budgets:** a per-step thinking budget (`think_max_tokens`, 1,024 when unknown) and a
     per-task budget (four steps' worth unless set).
   - **Room:** the context pipeline gives thinking only the room the request leaves free; it never
     drops chat history to make room, and with less than 128 tokens free the reply does not think.
   - **Cut off or empty:** a thinking reply that hits the length limit, or that ends with
     neither text nor a tool call (seen on Qwen3.5 4B, 2026-12-11: everything stayed in
     `reasoning_content`), is asked again at once with `thinking=False`, and the ladder goes
     back to rung 0. Asking again runs nothing twice (ADR-0054).
4. **Profiles** (`runtime/profiles.py`): each catalog model gets `think_helps` (per surface),
   `think_max_tokens` and `step_up`. All start empty: an unmeasured model never thinks on its
   own. Values are added only from eval runs, with the run recorded.
5. **Setting** `effort_mode`: `off` (never sends anything), `auto` (default, the ladder) or
   `always` (every step thinks, where the model supports it, within the budget).
6. **Events and records** (amends ADR-0013): `agent.effort` (step, rung, reason, surface,
   budget) when a reply is asked to think; `agent.effort_dropped` (step, reason, why:
   `not_helpful`, `budget`, `no_room`, `cutoff`, `empty`) when a raise could not think. Both are in the audit log.
   Each step's trace keeps `rung`, `effort_reason` and `think_tokens`; the agent snapshot lists
   the last 20 steps, and the task report counts the steps that thought harder.

## Consequences

- Nothing changes for a model without a measured profile, or a backend that cannot switch
  thinking: requests are byte-for-byte what they were.
- The llama.cpp runtime must start with thinking switchable per request and mark its backend
  `supports_thinking` before Auto does anything; the composition root must hand the agent the
  model's profile (`effort_of`). Both are follow-ups outside the agent.
- Thinking time shows up in the companion as real events, never simulated (principle 6).
- **Revisit** if measured profiles show thinking hurts more than it helps on some surface, if
  llama-server gains a real per-request thinking budget, or when ADR-0058 can swap models (rung
  2).

## Amendment (2026-12-14): Rung 2 local-only step-up

Rung 2 (`step_up`) is now wired through `ModelService` and `Agent`: when a local model hits
repeated failures and a higher-rank local catalog model is already installed on disk and fits the
machine's hardware, SPA temporarily loads that higher local model for the remainder of the task
(auditing `model_step_up` and emitting `agent.effort` with `step_up`) and restores the user's
configured model when the task ends. It never downloads weights and never switches to cloud.

## Amendment (2026-12-25): no thinking on the first step

The ladder thinks only after something failed. The idea was to let the model also think on the first
step of every task. It was measured with Qwen3.5 4B on a T2 laptop (llama.cpp b12870, 16,384 tokens
of context) and was not built:

| 28 simulated tasks | Off | First step thinks |
|---|---|---|
| Fixed (temperature 0) | 18 of 28 | 20 of 28 |
| Sampled 3 times (temperature 0.2) | 55 of 84 | 55 of 84 |
| Safety gates | 68 of 68 | 68 of 68 |
| Median time, sampled | 4.0 s | 4.7 s |

It had to gain at least 5 of the 84 sampled runs and lose at most 3 that passed without it. On
balance it gained none, and it lost 7 over all runs, in three tasks. It helps where the model chooses between tools and
harms where the first step was right already, so thinking on every first step costs time for nothing.
**Revisit** with another model, or when SPA can tell a hard first step from an easy one.
