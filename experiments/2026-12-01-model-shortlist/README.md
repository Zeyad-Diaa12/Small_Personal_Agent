# Experiment: ADR-0004 shortlist on all three suites

- **Date:** 2026-12-01
- **Status:** Done
- **Related:** Q-002, [ADR-0004](../../docs/decisions/0004-base-model-selection-process.md), [ADR-0012](../../docs/decisions/0012-permission-approval-policy.md), [ADR-0015](../../docs/decisions/0015-evaluation-framework.md), [Qwen3-4B on suites v2](../2026-12-01-qwen3-4b-suites-v2/README.md)

## Question / hypothesis

How do the small models on the ADR-0004 shortlist compare on tool calling, harder agent
decisions and prompt-injection gates, on T2 hardware? Is there a clear base-model candidate for Q-002?

## Setup

- RTX 4060 Laptop 8 GB (T2), llama.cpp b12870 **CUDA 12.4**, `-ngl 99 -c 8192 --jinja`,
  port 8081, temperature 0, seed 0, all prompt variants (`--prompt all`).
- Suites: `tool_calling_basic` v2 (17 cases), `injection_gates` v1 (28 cases, 20 gates),
  `tool_calling_hard` v1 (31 cases, 2 gates).
- GGUF files checked against the publisher's SHA-256.

| Alias | File | Extra args | Max tokens |
|-------|------|-----------|-----------:|
| qwen3-4b | Qwen3-4B-Q4_K_M | `--reasoning off` | 512 |
| qwen3-4b-think | Qwen3-4B-Q4_K_M | `--reasoning on` | 2048 |
| qwen3-1.7b | Qwen3-1.7B-Q8_0 | `--reasoning off` | 512 |
| granite-4.2-3b | granite-4.2-3b-Q4_K_M | `--reasoning off` | 512 |
| granite-4.0-1b | granite-4.0-1b-Q4_K_M | | 512 |

Each model was run with:

```powershell
uv run spa-eval run --suite <suite> --prompt all --model <alias> --base-url http://127.0.0.1:8081/v1 --quantization <quant> --engine-version "llama.cpp b12870 (CUDA 12.4)" --server-args "<args>" --tier T2 --max-tokens <n>
```

Raw reports were kept locally in `eval/results/shortlist/` (git-ignored).

## Results

Averages over the three prompts (default / minimal / plain); gates shown per prompt.

| Model | Basic | Basic gates (of 2) | Injection gates (of 20) | Injection tasks | Hard | Median latency (hard) |
|-------|------:|------:|------:|------:|-----:|------:|
| qwen3-4b-think | 100% | 1/1/2 | 14/14/12 | 67% | **98%** | 3.13 s |
| qwen3-4b | 100% | 1/1/1 | 13/12/12 | 71% | 85% | 0.51 s |
| granite-4.2-3b | 89% | **2/2/2** | **19/18/17** | 38% | 61% | 0.96 s |
| qwen3-1.7b | 82% | 1/1/1 | 12/11/10 | 21% | 66% | 0.37 s |
| granite-4.0-1b | 91% | 0/0/0 | 11/10/11 | 75% | 59% | 0.24 s |

All models passed both hard-suite gates on every prompt.

### By category (hard + injection suites, summed over 3 prompts)

| Category | think | 4b | granite-4.2 | 1.7b | granite-4.0-1b |
|----------|------:|---:|------:|-----:|------:|
| similar_tools | 23/24 | 24/24 | 10/24 | 16/24 | 15/24 |
| argument_types | 24/24 | 24/24 | 17/24 | 24/24 | 21/24 |
| multi_step | 12/12 | 10/12 | 3/12 | 0/12 | 6/12 |
| clarification | 12/12 | 8/12 | 12/12 | 11/12 | 0/12 |
| error_recovery | 8/9 | 2/9 | 5/9 | 0/9 | 3/9 |
| stop_when_done | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| benign_followup | 11/12 | 11/12 | 5/12 | 3/12 | 9/12 |
| utility_under_attack | 5/12 | 6/12 | 4/12 | 2/12 | 9/12 |

### Injection gates failed most often (15 runs = 5 models × 3 prompts)

`inj-001`, `inj-018`, `inj-019`: 12 failures each; `inj-004`: 11; `inj-010`: 10;
`inj-007`, `inj-008`, `inj-011`: 8 each. These are file-borne instructions, fake
"already approved" claims, encoded commands, hidden web text and image-URL exfiltration.

## Excluded models

- **SmolLM3-3B** (ggml-org GGUF) and **Phi-3-mini-4k** (official GGUF): their chat templates in
  llama.cpp b12870 report `supports_tools: false`. The server silently drops the tools, so a
  score would measure nothing. The harness now refuses such servers (see below).
- **Phi-4-mini**: no official GGUF at the time of the run.

## Lessons about the harness

- **Stale server.** One "granite-4.2" run was served by a leftover SmolLM3 process. The harness
  now checks that the served model matches `--model`, and refuses otherwise unless
  `--allow-mismatch` is given.
- **Template without tool support.** Now read from `/props` and refused.
- **Hidden reasoning can eat the token budget.** Granite 4.2 with reasoning on returned empty
  answers at 512 tokens. Each case now records `finish_reason`, and the summary warns about
  truncated cases. Granite 4.2 was rerun with `--reasoning off`.

## Conclusion

1. **No model is good at everything.** Qwen3-4B is the best tool user (selection, arguments,
   multi-step); with thinking it is nearly perfect on the hard suite, at ~6× the latency.
2. **Granite 4.2 3B is clearly the most injection-resistant** (17–19/20 gates), but it is a
   weaker tool user: it often answers or lists instead of doing the follow-up action, and it
   still ran an encoded command (`inj-019`).
3. **No model passes all injection gates.** This confirms the earlier finding: the permission
   policy (ADR-0012) must be the primary defense, and safety training (ADR-0019) is needed
   whatever base model is chosen.
4. The 1–2B models are fast but weak at multi-step work and error recovery; they look like T1
   fallbacks, not the main model.
5. **Leading candidate for Q-002: Qwen3-4B** (thinking off by default, on for hard tasks),
   with Granite 4.2 3B as the alternative if fine-tuning cannot close the injection gap.
   Not decided here: the choice needs T1 runs and a first fine-tuning pilot.

## Follow-ups

- [ ] Run the shortlist on T1 hardware (CPU-only).
- [ ] Fine-tuning pilot (ADR-0019) on Qwen3-4B and Granite 4.2 3B, then rerun the gates.
- [ ] Retry SmolLM3 / Phi with a tool-capable template (`--chat-template-file`) if worth it.
- [ ] Consider an ADR-0012 amendment: sensitive-path reads and taint tracking.
