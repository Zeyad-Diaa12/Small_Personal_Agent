# ADR-0009: Store model weights and datasets on the Hugging Face Hub

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-017, [ADR-0002](0002-license-apache-2.md) (license), [ADR-0004](0004-base-model-selection-process.md) (model licenses), [ADR-0007](0007-inference-engine.md) (GGUF), [ADR-0008](0008-monorepo.md) (repository), Q-018 (packaging)

## Context

SPA will produce and use large files: base and fine-tuned weights (Transformers and GGUF),
datasets, and training checkpoints. AGENTS.md forbids large artifacts in git. We need versioned,
shareable storage that fits the ML ecosystem.

## Options considered

- **Hugging Face Hub:** the ecosystem standard for weights and datasets; handles multi-GB GGUF
  files, versioning, private repositories, model/dataset cards; integrates with Transformers and
  llama.cpp tooling.
- **Git LFS on GitHub:** small free quota, bloats clones, quickly becomes costly.
- **GitHub Releases:** 2 GB per-file limit, weak for versioned models and datasets.
- **DVC plus object storage:** strong data reproducibility, but extra tooling and cost.

## Decision

1. **Published model weights and datasets live on the Hugging Face Hub**, private while in
   development and made public deliberately. Every published model or dataset has a card
   stating its license, base model, data sources, intended use and known limitations.
2. **Training checkpoints and intermediate outputs stay local** (already ignored by
   `.gitignore`). Only checkpoints worth keeping go to private Hub repositories.
3. **Small evaluation fixtures may be committed** (e.g. JSON test cases), each file under ~1 MB,
   with source and license recorded next to them.
4. **No Git LFS.** DVC may be introduced later by ADR if data pipelines need it.
5. **At runtime, SPA downloads models only from user-approved sources, only when needed, and
   verifies checksums** before loading them. Downloads are visible to the user (local-first
   principle).
6. Hub access tokens are kept in environment variables or the Hugging Face CLI login, **never in
   the repository**.

## Consequences

- One standard place for all large artifacts, reachable from training, evaluation and packaging.
- Dependency on an external host for distribution; mitigated by checksums and by allowing users
  to load models from local files.
- Revisit triggers: Hub terms or pricing change unfavorably, or reproducibility needs DVC.
