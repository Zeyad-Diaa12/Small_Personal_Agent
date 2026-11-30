# ADR-0003: Support several target hardware tiers

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-004 in [open-questions.md](open-questions.md); informs Q-002 (model), Q-003 (inference), Q-013 (companion)

## Context

SPA's vision is to make personal agents accessible "regardless of hardware capabilities". Model
size, inference engine and companion design all depend on what "modest hardware" means. One
target either leaves weak machines out or wastes stronger ones.

## Options considered

- **A single low tier (CPU-only laptop):** most accessible, but caps capability everywhere.
- **A single mid tier (16 GB + small GPU or Apple Silicon):** better agent quality, but leaves
  many users out.
- **Several tiers:** one agent and runtime, with model size and features scaled to the device.

## Decision

SPA targets **three tiers**. The agent, runtime and companion are the same on all of them;
mainly the model size (and optional features) changes.

| Tier | Reference hardware | SPA's budget (model + runtime) | Expected experience |
|------|--------------------|--------------------------------|---------------------|
| **T1 — Light** (minimum) | 8 GB RAM, CPU only, no dedicated GPU | ≤ ~2.5 GB RAM | Small model; core tool calling and simple multi-step tasks; reduced vision features |
| **T2 — Standard** (main target) | 16 GB RAM, plus a 4–8 GB GPU *or* Apple Silicon unified memory | ≤ ~5 GB RAM/VRAM | Full agent loop, tool calling, MCP, basic computer use |
| **T3 — Enhanced** | 32 GB+ RAM and/or a GPU with ≥ 12 GB VRAM | ≤ ~10 GB RAM/VRAM | Larger model or extra models (e.g. vision), longer context, faster |

Rules that follow:

1. **T2 is the primary design and evaluation target.** T1 must stay usable and is tested
   regularly. T3 is optional extra capability.
2. **The budgets above are for all of SPA** (model, runtime, memory, companion), so the user's
   own apps keep running. The companion itself aims for negligible CPU/GPU when idle.
3. **Graceful degradation:** SPA detects the device and picks a tier automatically, and the
   user can override it. Missing capabilities are disabled clearly, never faked.
4. **Evaluation** reports results per tier (quality, latency, memory, energy).

The numbers are starting budgets, to be refined with Phase 1 measurements by a superseding ADR
if needed.

## Consequences

- Model selection (Q-002) must produce a **family or set of models** that covers the tiers,
  preferably from one family so fine-tuning and prompts carry across sizes.
- The inference engine (Q-003) must run well on CPU, NVIDIA/AMD GPUs and Apple Silicon.
- Benchmarks and CI need representative T1 and T2 hardware profiles.
- Revisit triggers: Phase 1 shows T1 cannot do useful agent work within budget, or typical
  consumer hardware shifts significantly.
