# Experiment: grounding computer use for a 4B model

- **Date:** 2026-12-03
- **Status:** Done
- **Owner:** SPA maintainers
- **Related:** [ADR-0035](../../docs/decisions/0035-grounded-computer-use.md),
  [ADR-0026](../../docs/decisions/0026-computer-use-cua-driver.md),
  [ADR-0029](../../docs/decisions/0029-deferred-tools.md)

## Question / hypothesis

Can SPA's computer use, on the local 4B model, finish small tasks in real Windows apps, and does
grounding each action (labels, a report of what changed, the default window) make it more
reliable than addressing controls by row number?

## Setup

- Hardware: laptop, RTX 4060 Laptop GPU (8 GB), Windows 11.
- Software: SPA core from `main` (d40f740) and from `feat/computer-use-grounding`; llama.cpp
  b12870 CUDA build; cua-driver 0.71.1 (telemetry and update checks off).
- Model: Qwen3.5-4B Q4_K_M, all layers on the GPU, 16k context, reasoning off, temperature 0.2.
- Apps: Windows Calculator, and the SPA Test Pad (`eval/src/spa_eval/fixtures/test_pad.ps1`).
- Approvals: window actions and `launch_app` approved for the task, everything else rejected.

```powershell
uv run spa-eval desktop --gguf models\gguf\Qwen3.5-4B-Q4_K_M.gguf --llama-server models\llama.cpp\b12870-cuda\llama-server.exe
```

The `main` run used the same suite against `main`'s core (its packages first on `PYTHONPATH`).

## Metrics

A run passes when the app itself shows the expected state (read with `cua-driver call`) and,
where the task asks a question, the answer has the expected text. Each task ran 3 times; steps
are tool calls; the step budget was 20.

## Results

| Task | `main` | branch | Mean tool calls (`main` → branch) |
| --- | --- | --- | --- |
| Calculator: 37 × 24 by its buttons | 2/3 | 3/3 | 5 → 9.3 |
| Calculator: Scientific mode, √144 | 0/3 | 3/3 | 20 → 10.7 |
| Test Pad: type a line | 3/3 | 3/3 | 3.3 → 3.3 |
| Test Pad: read the note | 3/3 | 3/3 | 2 → 2 |
| Test Pad: replace a word | 3/3 | 3/3 | 4.7 → 3.7 |
| Test Pad: fill in and save a form | 0/3 | 3/3 | 16 → 8 |
| **All** | **11/18** | **18/18** | |

What the runs showed on the way:

- **Row numbers versus labels.** On `main` the model pressed the wrong Calculator buttons: the
  tree said `[35] Button "Seven"`, and it counted rows instead. With labels, SPA corrected the
  number three times in one task when the label disagreed with it.
- **Silent actions.** Each click returned "Sent, effect not verified", so a mistake surfaced only
  after a full read. With a report (`~ [8] Text "Display is 7"`) the model checked each step.
- **`run_steps` loops.** Every form run that ran out of steps was the model retrying `run_steps`
  with steps it does not take (for example an `invoke` step). With single actions reporting
  what they did, `run_steps` left the set sent every step.
- **A misleading report.** A diff covers numbered rows only. "The window did not change" after
  pressing ×, whose effect shows in an unnumbered expression line, made the model press it again;
  the report now says that text without a number may have changed.
- **Everyday apps carry user data.** Windows 11 Notepad reopens the user's own documents, so an
  early version of the suite put their names in front of the model. The suite now draws its own
  window and never uses an everyday editor.
- **With vision on** (the 4B model's projector), Scientific-mode √144 and the form passed (1 run
  each). The model kept to the text tree, as the prompt asks, so the screenshot-point path was
  not used; it is covered by unit tests only so far.
- One run per task is noise: the same task passed and failed on the same code. The suite repeats
  each task and reports a pass rate.

## Conclusion

Grounding fixed the failures a 4B model had in these tasks; all 18 runs passed. The suite is
small and its apps are simple, so this shows the mechanism works, not that computer use is
solved: apps with poor accessibility trees, longer tasks and other models remain untested.

## Follow-ups

- [ ] More apps in the suite (File Explorer in a scratch folder, Settings read-only, a browser
      page served locally) and a release gate on its pass rate.
- [ ] Measure the screenshot fallback on a surface without an accessibility tree.
- [ ] Run the suite on Gemma 4 E4B and on Qwen3.5 2B for Q-002.
