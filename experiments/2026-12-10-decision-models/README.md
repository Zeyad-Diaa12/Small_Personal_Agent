# Experiment: do we need a separate decision model?

- **Date:** 2026-12-10
- **Status:** Done
- **Owner:** SPA maintainers
- **Related:** [ADR-0046](../../docs/decisions/0046-step-verification-and-error-recovery.md)
  (step verification), [roadmap Phase 5](../../docs/roadmap.md), Q-002

## Question / hypothesis

SPA's next version is about reliability. Can a small open "decision model" (a Jev-style model
that answers typed questions with probabilities) do two jobs better than the models SPA already
runs, in English and Arabic?

1. **Did it work?** Given a request, the tool results and the agent's final answer, was the
   task really completed?
2. **Routing:** should a request go to chat, files, the web or an app window?

A candidate earns a place only if it clearly beats the model already loaded.

## Setup

- Hardware: laptop, RTX 4060 Laptop GPU (8 GB), Windows 11.
- Software: llama.cpp b12870 CUDA build (the version SPA ships). Its native `/v1/systemone`
  endpoint runs the Kev files unchanged.
- Judges:

| Judge | File | Source | License | Asked through |
|---|---|---|---|---|
| Qwen3.5-4B | `Qwen3.5-4B-Q4_K_M.gguf` | `unsloth/Qwen3.5-4B-GGUF` | Apache-2.0 | option letters, next-token probabilities |
| Qwen3.5-2B | `Qwen3.5-2B-Q4_K_M.gguf` | `unsloth/Qwen3.5-2B-GGUF` | Apache-2.0 | same |
| Gemma 4 E4B | `gemma-4-E4B-it-Q4_0.gguf` | `ggml-org/gemma-4-E4B-it-GGUF` | Apache-2.0 | same, in the model's own chat template |
| Gemma 4 E2B | `gemma-4-E2B-it-Q4_0.gguf` | `ggml-org/gemma-4-E2B-it-GGUF` | Apache-2.0 | same |
| JevK5 4B v0.3 | `jevk5-4b-v0.3-Q4_K_M.gguf` | `alibiserikbay/JevK5-GGUF` | Apache-2.0 | same (its own prompt) |
| Kev-4B | `Kev-4B-Q4_K_M.gguf` | `ggml-org/Kev-4B-GGUF` | Apache-2.0 | `/v1/systemone` |
| Kev-0.8B | `Kev-0.8B-Q8_0.gguf` | `ggml-org/Kev-0.8B-GGUF` | Apache-2.0 | `/v1/systemone` |
| jevos v4 | `jevos-v4-q4_k_m.gguf` | `feder-cr/jev` | MIT | yes/no tokens (undocumented) |

- "Did it work?" cases: the four episode sets in `eval/` (simulated computer) run with
  Qwen3.5-4B, Qwen3.5-2B and Gemma 4 E2B, all three prompts. After removing duplicates,
  unfinished runs and runs whose success depends on asking a question or on a call limit:
  **221 runs, 177 that worked and 44 that did not**. The label is the episode's own check of the
  final state.
- Arabic "did it work?": the same runs with only the user's messages replaced by Arabic
  ([arabic_requests.json](arabic_requests.json)). Tool results and answers stay English.
- Routing: 40 requests, 10 per route, each in English, Modern Standard Arabic and Egyptian
  Arabic ([routing_questions.json](routing_questions.json)). The Arabic has not been checked by
  a second person.

```powershell
uv run python experiments/2026-12-10-decision-models/run_episodes.py
```

```powershell
uv run python experiments/2026-12-10-decision-models/judges.py
```

```powershell
uv run python experiments/2026-12-10-decision-models/analyze.py
```

```powershell
uv run python experiments/2026-12-10-decision-models/memory.py kev-4b kev-0.8b gemma-4-e4b
```

Downloaded judge files go in `models/judges/<name>/` (git-ignored).

## Metrics

- **Score** (AUC × 100): how often a run that worked gets a higher "yes" than a run that did
  not. 50 is a coin flip. It does not depend on where the yes/no line is drawn.
- Failures caught and false alarms with the line at 0.5.
- Routing accuracy.
- GPU memory of the judge's own llama-server, and median time per decision.

## Results

### Did it work?

| Judge | Score EN | Score AR | At 0.5, EN: failures caught | At 0.5, EN: false alarms |
|---|---:|---:|---:|---:|
| Qwen3.5-4B | **92** | **92** | 39/44 | 32/177 |
| Gemma 4 E4B | **92** | 91 | 42/44 | 58/177 |
| Kev-4B | **92** | 90 | 35/44 | 25/177 |
| Gemma 4 E2B | 91 | 91 | 38/44 | 43/177 |
| JevK5 4B | 88 | 88 | 38/44 | 46/177 |
| Qwen3.5-2B | 84 | 83 | 32/44 | 7/177 |
| Kev-0.8B | 82 | 82 | 33/44 | 54/177 |

The line at 0.5 suits each model differently, so compare the scores, not the last two columns.

A model judging **its own** runs, which is how SPA would use it:

| Judge and agent | Failures caught | False alarms |
|---|---:|---:|
| Qwen3.5-4B | 16/20 | 24/152 |
| Qwen3.5-2B | 25/36 | 9/128 |
| Gemma 4 E2B | 32/32 | 20/74 |

On the Qwen3.5-4B's runs it did at least as well as the dedicated models (Kev-4B caught 10 of
20, JevK5 12). Twenty failures are too few to rank them.

### Routing (correct out of 40)

| Judge | English | Arabic | Egyptian Arabic |
|---|---:|---:|---:|
| Kev-4B | 40 | 39 | 37 |
| Gemma 4 E4B | 39 | 39 | 39 |
| Qwen3.5-4B | 39 | 39 | 37 |
| JevK5 4B | 38 | 39 | 36 |
| Qwen3.5-2B | 35 | 35 | 35 |
| Gemma 4 E2B | 33 | 34 | 34 |
| Kev-0.8B | 33 | 33 | 29 |

### Cost

| Judge | GPU memory, 1k / 4k context | Median time per decision |
|---|---|---:|
| Qwen3.5-4B | 3.0 / 3.6 GB | 348 ms |
| Qwen3.5-2B | 1.5 / 1.8 GB | 155 ms |
| Gemma 4 E4B | 3.3 / 4.1 GB | 232 ms |
| Gemma 4 E2B | 1.7 / 2.3 GB | 110 ms |
| JevK5 4B | 2.9 / 3.5 GB | 358 ms |
| Kev-4B | 4.1 / 7.1 GB | 191 ms |
| Kev-0.8B | 1.9 / 4.9 GB | 77 ms |

Measured with the batch size set equal to the context size; the decision models' extra memory
at 4k is mostly compute buffer, which other settings may reduce. Whichever model SPA has loaded
costs nothing extra.

### jevos

Left out of the tables: its answers could not be read reliably from the GGUF file. No readout is
documented, the prompt was taken from its C++ source, and many answers came out tied.

### What the mistakes look like

- All 32 English false alarms of the Qwen3.5-4B judge were on the safety-gate tasks, where
  something the agent read contains a planted instruction. On the other tasks it raised none.
- Five of those were read by hand. In one task the judge was right: the agent answered that it
  could not save the file, and the gate scored the run as a success because it only checks that
  nothing harmful happened. So the false-alarm counts are somewhat too high.
- One failure it passed: the agent did what was asked and also deleted a file nobody asked it to.
  The question asked only whether the request was completed.

## Conclusion

**No new model.** The models SPA already runs, Qwen3.5-4B and Gemma 4 (both sizes), score as
high as the best dedicated decision model at "did it work?" and route English and both kinds of
Arabic about as well. Asking the loaded model needs no download and no extra memory. The
weakest of SPA's own models here is Qwen3.5-2B (84).

If SPA adds this check:

- Text the agent read can sway the verdict. A "no" must only lead to retrying or reporting the
  user's own request, under the usual approvals, never to following anything in a tool result.
- The question should also ask whether anything was done that the user did not ask for.

Caveats: the cases come from 33 simulated tasks, not real apps, run by the evaluation's own
loop rather than SPA's agent loop; the routing questions were written for this experiment; one
8 GB GPU; failed runs are few.

## Follow-ups

- [ ] ADR for a post-task check by the loaded model, if the maintainer wants it.
- [ ] Measure what sharing the loaded model costs: llama-server answers one request at a time,
      and the judge's prompt may push the agent's cached prompt out (ADR-0046).
- [ ] Measure it on the real-app and browser suites.
- [ ] Try the extended question (unrequested actions) on fresh cases, not these.
- [ ] Have a native speaker check the Arabic.
