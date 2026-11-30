# ADR-0006: Python for the core, training and evaluation; companion as a separate process

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-006, Q-019 (Python part), Q-012 (agent-event contract), Q-013 (companion technology), [ADR-0005](0005-os-targets.md)

## Context

SPA has three main parts: (1) model training, evaluation and experiments; (2) the agent core
(loop, tools, MCP, memory, safety, model interface); (3) the desktop companion. The project is
in a research phase run mostly by one developer, so speed of iteration matters most. Memory
budgets (ADR-0003) and packaging matter later.

## Options considered (agent core)

- **Python:** same language as the ML stack, official MCP SDK, bindings for every local
  inference runtime, fastest to iterate. Weaker at packaging, idle memory and parallelism.
- **TypeScript:** first-class MCP SDK and good for extensions, but adds a second language next
  to the ML work.
- **Rust:** small, fast, single binary, but slow to iterate during research.

## Decision

1. **Python** is the language for training, evaluation, experiments, and the first
   implementation of the agent core.
2. **The desktop companion runs as a separate process.** It talks to the core only through the
   agent-event contract (Q-012) over a local connection. Its language is decided together with
   its UI technology (Q-013). The core must never import UI code.
3. **Performance-critical parts may later move to Rust** (or another compiled language), each
   with its own ADR and only when measurements show a problem against the ADR-0003 budgets.
4. **Python tooling** (resolves the Python part of Q-019):
   - Minimum version **Python 3.12**. Developers may use newer versions; CI tests the minimum
     and the latest.
   - **uv** for environments, dependencies and lockfiles (`pyproject.toml` + `uv.lock`).
   - **ruff** for linting and formatting.
   - **pytest** for tests.
   - **Type hints required** on public functions; a type checker is chosen when the first
     package is created.
   - The config files are added together with the first real package, not before.

## Consequences

- One language for the whole research phase. The ML, eval and agent code can share code.
- The process boundary to the companion keeps intelligence and presence loosely coupled (see
  [capability map](../capability-map.md)) and leaves the UI technology fully open.
- Packaging Python for end users (Q-018) and keeping its memory use within the T1 budget are
  known risks that must be measured early.
- Revisit triggers: the Python core cannot meet T1 budgets, or packaging becomes a blocker for
  users.
