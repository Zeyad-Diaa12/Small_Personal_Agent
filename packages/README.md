# packages/

Python packages that make up SPA's runtime, managed as members of the root **uv workspace**
([ADR-0006](../docs/decisions/0006-languages-and-python-tooling.md),
[ADR-0008](../docs/decisions/0008-monorepo.md)).

| Package | Import name | Purpose |
|---------|-------------|---------|
| [spa-model](spa-model/) | `spa_model` | Model interface: message/tool types, the backend protocol, and backends ([ADR-0004](../docs/decisions/0004-base-model-selection-process.md), [ADR-0007](../docs/decisions/0007-inference-engine.md)) |

Conventions:

- One package per folder, `src/` layout, tests in `<package>/tests/`.
- Distribution names use `spa-<name>`; import names use `spa_<name>`.
- Runtime dependencies need an ADR (AGENTS.md §2). See
  [ADR-0022](../docs/decisions/0022-eval-harness-dependencies.md) for the current list.
