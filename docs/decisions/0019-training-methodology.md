# ADR-0019: Training methodology and cloud-notebook training

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-015; [ADR-0002](0002-license-apache-2.md) (licenses), [ADR-0004](0004-base-model-selection-process.md) (base models), [ADR-0006](0006-languages-and-python-tooling.md), [ADR-0007](0007-inference-engine.md) (GGUF), [ADR-0009](0009-artifact-storage.md) (Hugging Face Hub), [ADR-0010](0010-ci-type-checking-pre-commit.md), [ADR-0015](0015-evaluation-framework.md)

## Context

SPA's research goal is to specialize small models so they perform agentic tasks normally
associated with much larger models. Training must be affordable, reproducible and license-clean.
Fine-tuning will **not** be done on the maintainer's own device; it runs on cloud notebook and
GPU rental services (e.g. Google Colab, Kaggle Notebooks, vast.ai), which are ephemeral and
time-limited.

## Decision

### 1. Methods, in order

1. **Supervised fine-tuning with LoRA/QLoRA** on agent trajectories
   (instruction → plan → tool calls → observations → result).
2. **Preference optimization** (e.g. DPO) for safety, clarification, injection resistance and
   recovery.
3. **Reinforcement learning with verifiable rewards** (sandboxed task completion) later, by
   separate ADR.

### 2. Data sources

- **Distillation** from larger **open-weight teacher models whose licenses allow training on
  their outputs**. Services or models whose terms forbid this are excluded.
- **Self-generated, verified data:** the model attempts tasks in a sandbox; only verified
  successes (and labeled failures for preference data) are kept.
- **Public datasets** only after checking that their license is compatible.
- Every dataset records its sources, licenses, generation method and version (dataset card,
  ADR-0009).
- **User data and memories are never used for training** unless the user explicitly opts in.

### 3. Tooling

- Hugging Face **TRL + PEFT** (Apache-2.0) on Transformers (ADR-0007). Acceleration libraries
  (e.g. Unsloth) may be used if their license is compatible.
- Training code lives in `training/` as **importable Python modules and scripts**.

### 4. Cloud notebook workflow

- **Notebooks are thin launchers:** they install the pinned environment, pull the repository at
  a specific commit, read secrets, and call the training scripts. No training logic lives only
  in a notebook, so runs are reproducible and portable across Colab, Kaggle, vast.ai and others.
- **Pinned environments:** dependencies come from the repository's lockfile (`uv`, ADR-0006),
  exported to a requirements file for platforms without `uv`.
- **Resumable runs:** sessions are time-limited, so training checkpoints regularly and can
  resume. Checkpoints worth keeping are pushed to **private Hugging Face Hub repositories**
  (ADR-0009). Nothing important lives only on the notebook's disk.
- **Secrets** (Hugging Face tokens, etc.) come from the platform's secret manager or
  environment variables, **never typed into notebook cells or committed**.
- Notebooks committed to the repository have **outputs stripped** (pre-commit hook, ADR-0010).
- Each run logs commit hash, config, data version, seed and platform/GPU type.
- Paid GPU rentals are decided per run by the maintainer.

### 5. Evaluation gate

Every trained model is evaluated with the ADR-0015 harness, **including after GGUF
conversion and quantization**, and must pass all safety gates before it can be published or
chosen. Training targets the weakest measured skills first.

## Consequences

- Training is decoupled from any single cloud provider.
- Free tiers may limit run size; larger runs need paid rentals.
- Revisit triggers: license terms for teacher models change, or a training method clearly
  outperforms SFT + DPO at our scale.
