# ADR-0004: Base model selection criteria and shortlist

- **Status:** Accepted (process). The final model choice stays open as Q-002.
- **Date:** 2026-11-30 (shortlist updated 2026-12-01)
- **Related:** Q-002, [ADR-0002](0002-license-apache-2.md) (license), [ADR-0003](0003-target-hardware-tiers.md) (tiers), Q-015 (training), Q-016 (evaluation)

## Context

The base model is SPA's most consequential technical choice, and it should be made on measured
evidence, not reputation. ADR-0003 requires a model at each hardware tier, and ADR-0002 requires
licenses that let us publish fine-tuned weights. Small models change quickly, so the shortlist
must be re-checked when Phase 1 starts.

## Decision

### 1. Hard requirements (a candidate is excluded if it fails any)

- **License:** permissive and compatible with Apache-2.0 (Apache-2.0, MIT or similar), and it
  allows fine-tuning and redistributing derived weights. Custom licenses that add usage
  restrictions (e.g. Llama, Gemma terms) are excluded unless a later ADR makes an exception.
- **Sizes:** a family with sizes that fit each tier within the ADR-0003 budgets after
  quantization: roughly ~1–2B for T1, ~3–4B for T2, ~7–9B for T3.
- **Openly downloadable weights**, runnable offline.
- **Tool/function calling** support in the chat template, or a clear structured-output format.

### 2. Scored criteria (in priority order)

1. Tool-calling accuracy: correct tool chosen, valid arguments, many tools in context.
2. Multi-step planning, and recovery after tool errors.
3. Following instructions, and asking for clarification when needed.
4. Usable context length, and quality at long contexts (large tool lists from MCP).
5. Speed and memory at each tier after quantization (tokens/s, time to first token, RAM/VRAM).
6. Ease of fine-tuning: tooling, documentation, community, availability of base and instruct versions.
7. A matching vision model in the same family (for computer use), as a bonus.
8. Multilingual ability, as a bonus.

### 3. Initial shortlist (to be re-verified when Phase 1 starts)

- **Qwen** family: most sizes Apache-2.0, strong tool calling, many sizes, vision variants.
- **IBM Granite** family: Apache-2.0, designed for tool use and enterprise tasks.
- **Phi** family: MIT, strong reasoning for its size; fewer sizes.
- **SmolLM** family: Apache-2.0, very small; T1 reference only.
- Newer permissive releases that meet the hard requirements may be added.

Each model's license is checked **per model and per version**, since licenses differ even within
a family.

### 3a. Shortlist update (2026-12-01, after the first Phase 1 runs)

Re-verified against the hard requirements and measured with the Phase 1 harness
([shortlist run](../../experiments/2026-12-01-model-shortlist/README.md),
[newer candidates](../../experiments/2026-12-01-newer-model-candidates/README.md)):

| Family | Status | Reason |
|--------|--------|--------|
| **Qwen3.5** (0.8B, 2B, 4B, 9B) | **Added, leading** | Apache-2.0; sizes for every tier; best gates and tool use |
| **Gemma 4** (E2B, E4B) | **Added, leading** | Gemma 4 is Apache-2.0 (earlier Gemma versions had custom terms and stay excluded) |
| **Ministral 3** (3B, 8B, `-2512`) | Added | Apache-2.0; behind the leaders (older Ministral-8B-2410 uses a research license: excluded) |
| Qwen3 | Kept as baseline | Superseded by Qwen3.5 in every measured category except similar-tool choice |
| Granite 4.x | Kept | Strong on injection gates, weak at tool use |
| SmolLM3 | Dropped | Its chat template in llama.cpp b12870 has no tool support |
| Phi-3-mini / Phi-4-mini | Dropped | Phi-3 template has no tool support; no official Phi-4-mini GGUF |
| LFM3 | Excluded | LFM Open License limits commercial use by revenue: not Apache-compatible |

The final comparison for Q-002 is between Qwen3.5 and Gemma 4. Both are kept as working models
(switchable behind the model interface) until a fine-tuning pilot decides, after the rest of
the harness is built ([comparison](../../experiments/2026-12-01-final-model-comparison/README.md)).

### 4. How the final choice is made

- Phase 1 builds a minimal evaluation harness (Q-016) and runs every shortlisted model, at each
  tier it fits, on the same tasks, with results kept in `experiments/`.
- The base model is chosen with a **superseding ADR** that cites those results. The choice may
  be one family for all tiers (preferred) or different families per tier if the evidence is
  strong.
- The runtime must keep models swappable behind a model interface. Nothing outside that
  interface may depend on a specific model.

## Consequences

- No model is "chosen" before the evaluation harness exists, which delays building but avoids
  rework.
- The evaluation harness becomes the first engineering priority.
- Revisit triggers: a new permissive model family clearly outperforms the shortlist, or no
  candidate meets the T1 budget.
