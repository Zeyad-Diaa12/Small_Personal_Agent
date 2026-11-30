# ADR-0008: Single repository (monorepo)

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-020, [ADR-0001](0001-record-architecture-decisions.md), [ADR-0006](0006-languages-and-python-tooling.md), Q-017 (artifact storage)

## Context

SPA will contain an agent core, model interface, training pipelines, evaluation, and a desktop
companion that is a separate process, possibly in another language. These parts change together
often (for example, the agent-event contract and the companion). The project is mostly
developed by one person in a research phase.

## Options considered

- **One repository:** cross-cutting changes in one commit, one place for issues and ADRs.
  CI must be path-aware, and mixed toolchains live side by side.
- **Several repositories:** clean boundaries and independent releases, but cross-repo changes
  and split documentation are costly for a small team.

## Decision

1. All SPA source code, docs, ADRs and experiments live in **this single repository**.
2. **Top-level areas are added only when their first real code arrives**, each introduced in a
   PR that updates the README repository map. The intended (not yet created) layout is:
   - `packages/`: Python packages (agent core, model interface, tools/MCP, …) in a
     **uv workspace** with a root `pyproject.toml`.
   - `training/`: fine-tuning and data pipelines.
   - `eval/`: evaluation harness and benchmarks.
   - `companion/`: the desktop companion, with its own toolchain (Q-013).
   - The existing `docs/` and `experiments/` stay as they are.

   Changing this layout requires an ADR that supersedes this one.
3. **CI is path-aware**: each area's checks run only when that area (or a shared contract)
   changes.
4. **Large artifacts never live here.** Model weights and datasets are published elsewhere
   (Q-017).
5. A part may be split into its own repository later, by ADR, only if it needs an independent
   release cycle or a separate contributor community.

## Consequences

- Shared contracts (agent events, tool schemas, the model interface) can be changed atomically
  with their producers and consumers.
- The root must stay tidy: new top-level entries follow AGENTS.md §4.
- Revisit triggers: CI time or repository size becomes a burden, or a part gains its own
  community and release cadence.
