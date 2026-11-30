# ADR-0002: License code and docs under Apache-2.0

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-001 in [open-questions.md](open-questions.md), Q-002 (base model), Q-017 (artifact storage)

## Context

SPA is open source and aims for wide adoption and an ecosystem of tools, MCP integrations and
extensions. The license is hard to change once outside contributors join. AI work raises patent
questions, and the project will combine third-party models and libraries with their own licenses.

## Options considered

- **MIT:** simplest and very popular, but has no explicit patent grant.
- **Apache-2.0:** permissive, with an explicit patent grant and a clause that ends the license
  for anyone who brings a patent claim. Standard in the AI/ML ecosystem.
- **MPL-2.0:** file-level copyleft. A middle ground, but less common in AI tooling.
- **GPL-3.0 / AGPL-3.0:** keep derivatives (and, with AGPL, hosted services) open, but
  discourage company adoption and can conflict with some model and library licenses.

## Decision

- **Code and documentation:** Apache License 2.0 (`LICENSE` at the repository root).
- **Contributions:** accepted under the same license (Apache-2.0 §5), certified with the
  [Developer Certificate of Origin](https://developercertificate.org/): every commit carries a
  `Signed-off-by:` line (`git commit -s`). No CLA.
- **Model weights and datasets:** **not covered by this ADR.** Their licenses depend on the base
  model and data sources and will be decided with Q-002 / Q-015 / Q-017.

## Consequences

- Anyone may use, modify and redistribute SPA, including in closed products, if they keep the
  notices. Patent grants protect users and contributors.
- Third-party dependencies must be Apache-2.0-compatible (e.g. MIT, BSD, Apache, ISC).
  GPL/AGPL dependencies need an ADR before they are added.
- Revisit trigger: an incompatible must-have dependency or base model, or a strong project need
  to prevent closed forks.
