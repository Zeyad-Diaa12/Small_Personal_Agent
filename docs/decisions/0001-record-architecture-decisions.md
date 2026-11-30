# ADR-0001: Record architecture decisions

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** [AGENTS.md §2](../../AGENTS.md), [open-questions.md](open-questions.md)

## Context

SPA is research-driven. At project start, no model, language, framework, runtime, UI
technology, OS target or deployment strategy has been chosen, and the brief explicitly asks to
avoid premature commitments. Choices will be made progressively, often by AI coding agents and
multiple contributors, so the reasoning behind each choice must survive beyond a single
conversation.

## Options considered

- **No formal process** — fast, but decisions get made implicitly (e.g. an agent adds a
  `package.json`) and the reasoning is lost.
- **Lightweight ADRs in the repo** — small markdown files, versioned with the code,
  reviewable in PRs.
- **External wiki / issue tracker only** — discoverable, but drifts from the code and is not
  visible to coding agents working in the repo.

## Decision

Use lightweight ADRs in `docs/decisions/`, numbered sequentially, using
[0000-template.md](0000-template.md). Any technical commitment — language, manifest,
dependency, top-level source directory, model, runtime, UI technology, storage of large
artifacts, license — requires an accepted ADR first. Undecided topics are tracked in
[open-questions.md](open-questions.md).

## Consequences

- Decisions are explicit, reviewable, and visible to humans and agents alike.
- Slight overhead per decision; mitigated by keeping ADRs short.
- Experiments remain free and throwaway; only their conclusions flow into ADRs.
- Revisit trigger: if the process becomes a bottleneck, simplify the template rather than
  dropping the practice.
