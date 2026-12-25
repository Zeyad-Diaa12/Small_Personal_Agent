# Specialized models: is a multi-model SPA worth it?

- **Date:** 2026-12-11
- **Status:** Parked. Nothing here is decided. The three decisions at the end wait for the
  maintainer; any part that is adopted becomes an ADR first.
- **Question:** Should SPA move to an architecture of specialized small models (Liquid AI's
  LFM3/LFM2.5 family, MolmoWeb 2 for browsing, DR Tulu 2 for deep research) that are loaded only
  when needed? If so, how does it connect, and what comes first?
- **Method:** two debates between AI models, both on 2026-12-11. The first ran two rounds,
  Claude Opus 5.5 against GPT-6.2 Sol. The second ran three rounds with Claude Opus 5.5, GPT-6.2
  Sol and Gemini 4 Neon, and Neon also judged. The debaters read the ADRs and the repository and
  checked contested facts on the web.
- **Sources:** [LFM3-1.7B](https://huggingface.co/LiquidAI/LFM3-1.7B),
  [LFM3-1.7B-GGUF](https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF),
  [LFM2.5-VL-450M-Extract](https://huggingface.co/LiquidAI/LFM2.5-VL-450M-Extract),
  [d1-omni-600M](https://huggingface.co/LiquidAI/d1-omni-600M),
  [DR Tulu 2 4B](https://huggingface.co/allenai/DR-Tulu2-4B),
  [MolmoWeb 2 4B](https://huggingface.co/allenai/molmoweb2_4B),
  [Micron model-loading white paper](https://www.micron.com/content/dam/micron/global/public/products/storage/ssds/client/3610/white-paper-3610-enabling-performance-ai-model-loading.pdf),
  [Phase A adaptive-effort run](../../experiments/2026-12-10-adaptive-effort/README.md),
  [decision-model experiment](../../experiments/2026-12-10-decision-models/README.md),
  [final model comparison](../../experiments/2026-12-01-final-model-comparison/README.md).

## The proposal

SPA interface → an always-loaded router (d1-omni-600M or a custom encoder) → an orchestrator
model (LFM3-1.7B or LFM3-Omni-2B) → specialists for the browser (MolmoWeb 2 4B), deep research
(DR Tulu 2 4B), screen reading (LFM3-VL-2B / LFM2.5-VL-450M), voice (LFM3-Audio/Omni),
long-term memory (LFM2.5-Embedding-350M) and tool retrieval (LFM2.5-ColBERT-350M) → a security
layer (PII detector, policy, confirmation) → execution (MCP, desktop, browser, APIs).

Two reasons drive it. SPA still falls short on some everyday tasks, though nobody can yet name
which ones. And the hope is for an architecture of specialized models, with harness engineering
that never loads them all at once, so SPA stays small and local.

The maintainer has read the LFM Open License and accepts it: SPA is free and earns nothing,
far below the $10M revenue cap. ADR-0004 §3a excludes LFM3 on license grounds, so any LFM model
needs an ADR that makes a checkpoint-specific exception.

## Verdict

**Not now. Later, at most one specialist, and only if a measured gap survives the cheaper
fixes.** All three debaters agreed.

- **Nothing measures the weakness yet.** The tasks SPA fails at aren't known, so no model or
  architecture can be judged against them.
- **The single model still has measured headroom.** In Phase A, thinking on every step
  (Always) passed 17 paired task runs that Off failed and failed 3 that Off passed: net +14,
  with all 108 gates held. The Q-002 fine-tuning pilot hasn't run.
- **Each extra model has a fixed cost for one developer:**
  - template, tool-parser and thinking-toggle checks on every llama.cpp update
  - evals per tier with every safety gate
  - a multi-GB download
  - switch time
  - a new target for prompt injection

## Dropped for good

- **An always-loaded router.** It breaks ADR-0058's under-200 MB standby budget. The
  decision-model experiment also found the loaded 4B models already route as well as a
  dedicated decision model (37–39 of 40).
- **A separate orchestrator model.** The ADR-0016 code controller is the orchestrator.
- **A PII model as a safety gate.** It has no llama.cpp path (ADR-0007), and ADR-0012 keeps
  policy in code. At most it could add a signal.
- **Embedding and ColBERT models,** while SQLite FTS (ADR-0034) and lexical `find_tools`
  (ADR-0029) keep working.

## Architecture, if a specialist is ever admitted

```text
Companion <-- model.switch, approvals, task report (ADR-0045) ----------+
   |                                                                    |
SPA controller (code): task, permissions, taint, approvals, Undo, budgets
   |-- Stage brief (goal, observations with sources, budget, tools) --> Stage (<= 1 per task)
   |<- Stage result (typed, treated as outside text, no thinking) -----/
   +-> model leases (amends ADR-0058): one model loaded at a time on T1/T2
   |      llama-server: main model <-- switch only between finished steps --> specialist
   +-> policy -> step executor -> files / browser / computer use / MCP
```

- **One controller and one task.** The controller owns every task, permission, taint state,
  approval, journal and Undo. A specialist works in a bounded `Stage` inside the existing task
  and never runs its own loop or writes memory.
- **Who can start a Stage.** Only code can start one: an explicit mode the user picks, or a
  failure the eval covers and the controller has checked on an untainted task. The model can't
  start one through a tool. Hiding such a tool after outside text would hide it exactly where
  research needs it, and leaving it visible lets injected text trigger a costly switch. Starting
  a Stage still goes through the ADR-0012 policy, ADR-0051 overrides and the audit log.
- **What crosses the boundary.**
  - Into the Stage: the user's own words, verified observations with their sources, the
    remaining budget, and a tool scope that can only shrink.
  - Out of the Stage: a typed result, fenced by `(task_id, lease_generation)` and treated as
    outside text, so the task becomes tainted. Thinking text is dropped (ADR-0056).
- **Switching.**
  - A switch happens only between finished steps, with no approval pending.
  - At most one Stage runs per task. The main model returns for the ADR-0054 outcome check,
    so a specialist never judges its own work. That means up to two loads per task.
  - An ADR-0054 retry never re-enters the Stage.
- **Failure and cancel.**
  - If a load fails, the main model carries on.
  - Cancel stops the load, discards late results and reconciles what already ran.
  - Approvals are checked again before dispatch.
- **What the user sees.**
  - A real `model.switch` event drives the companion.
  - The task report names the model behind each step.
  - Settings shows each model's license, size, tier and a Remove button.
- **A larger model in the same family** (4B → 9B) uses the same Stage, on T3 only. The 4B
  needs 3.6 GB on CPU, over T1's 2.5 GB; the 9B needs 5.4 GB RAM and 6.0 GB GPU, over T2's
  5 GB (ADR-0003).

## Plan, with a stop rule per step

| # | Step | Stop if |
|---|---|---|
| 0 | Time a real round-trip switch on T2 Vulkan and T1 CPU through `runtime/llama.py`, alongside step 1 | p50 over 15 s on a tier: models change only between tasks on that tier |
| 1 | Daily-use suite: 30–40 offline tasks in English, Arabic and Egyptian Arabic; fix the harness failures it finds | fewer than 5 failures survive the harness fixes, or none of them cluster in one capability: stop the multi-model work |
| 2 | Think on the first step (amends ADR-0056); run on T2, then T1. **Stopped 2026-12-25:** no gain on T2, 7 losses | it misses Off at temperature 0, gains fewer than 5 of 78 sampled runs, has more than 3 new paired losses, takes over 1.4× Off's median time on that tier, or loses a gate |
| 3 | Q-002 fine-tuning pilot: Qwen3.5-4B against Gemma 4 E4B | the held-out gain disappears after quantization, or a gate regresses |
| 4 | Only if T1 falls behind: a license-exception ADR, fix the hardcoded license in `runtime/profiles.py`, then test opt-in LFM3-1.7B against Qwen3.5-2B | the thinking toggle is unreliable on b12870, a parse failure, a gate lost, or under +10 points and under 30% faster |
| 5 | Only if a cluster of at least 5 failures survives: test that cluster's candidate on its own through `spa-model` at 16K, with SPA's tools | under +15 points on at least 40 held-out cases ×3 in the cluster's languages, or a gate lost |
| 6 | Only if step 5 passes: the lease + Stage ADR (amends ADR-0058), scripted-backend tests, then a T2 eval | under +10 points end to end, a T2 switch over 10 s p50 or 15 s p95, standby at 200 MB or more, or any policy, taint or Undo regression |

## Candidates, if the step-1 failures call for one

- **Research in English:** DR Tulu 2 4B (Apache-2.0).
  - It is a Qwen3.5-4B derivative with a byte-identical chat template, and on T2 it would
    replace the main model, not add to it.
  - Risks: it is English-only, it scores lower than Qwen3.5-4B on 5 of Ai2's 8 safety
    benchmarks, and it was trained with a 128K context and up to 150 calls. Its own harness
    uses paid search APIs.
  - SPA strips earlier reasoning (ADR-0056), which may cost quality but breaks no rule.
- **Flat fields from documents:** LFM2.5-VL-450M-Extract (about 332 MB).
  - Score it on exact field accuracy against the ADR-0030 projector and a deterministic
    extractor.
  - Liquid's 98.9% measures valid JSON, not correct fields, and Qwen3.5-2B scored higher on
    Liquid's own image judge.
- **Reasoning that keeps failing on T3:** Qwen3.5-9B.
- **Not candidates for a daily-use fix:**
  - Voice (LFM3-Audio/Omni) is a new feature that needs its own decision.
  - MolmoWeb 2 only for measured gaps in the DOM page reader. Its screenshot-coordinate
    clicks bypass the label-based checks of ADR-0040/0041.

## Facts checked during the debate

- LFM3-1.7B Q4_K_M needs llama.cpp b11960 or later. b12088 is the minimum only for the NVFP4
  file. SPA pins b12870.
- The "600M" model in the proposal is `d1-omni-600M`, an early research release built on
  LFM2.5.
- Real switch cost is unmeasured. `runtime/llama.py` stops the old server, starts a new one,
  polls health every 0.25 s and checks `/v1/models`, and the prompt cache is lost, so both
  directions pay a cold prefill. Micron's raw load times are only part of it. Step 0 measures
  the rest.
- `runtime/profiles.py` labels every catalog model Apache-2.0. That label must be fixed before
  any LFM checkpoint is offered.
- Errors corrected during the debate:
  - The Phase A write-up first said 16 wins and 7 losses; it is 17 and 3.
  - DR Tulu 2 was said to change Qwen's template; the template is identical.
  - Neon's early plan to step up the same family on T1/T2 breaks ADR-0003.

## Decisions waiting for the maintainer

1. **Measure and tune first:** run steps 0–3 before any multi-model or LFM code.
   Recommendation: yes.
2. **LFM stays opt-in.** It is never the Q-002 base, because ADR-0004 needs redistributable
   derived weights. It waits for step 4, which runs only if T1 falls behind. Recommendation:
   yes.
3. **Write down 5–10 real moments when SPA felt weak in daily use,** in English or Arabic.
   They become the first step-1 fixtures, with personal details removed. Recommendation: do it
   now.
