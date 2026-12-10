# ADR-0015: Hybrid evaluation framework

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-016; [ADR-0003](0003-target-hardware-tiers.md) (tiers), [ADR-0004](0004-base-model-selection-process.md) (model choice), [ADR-0007](0007-inference-engine.md) (inference confirmation), [ADR-0011](0011-tool-description-format.md), [ADR-0012](0012-permission-approval-policy.md)

## Context

Model selection (ADR-0004) and the inference engine (ADR-0007) both wait on Phase 1
measurements, so evaluation is the first engineering priority. Public benchmarks give
comparability but do not cover SPA's risk levels, approval policy, MCP discovery or per-tier
budgets.

## Options considered

- **Public benchmarks only:** comparable, no build effort, but missing SPA-specific behavior;
  some are large or need cloud setups.
- **Own suite only:** precise for SPA, but not comparable with published results.
- **Hybrid:** own core suite plus selected public benchmarks through one harness.

## Decision

1. **An SPA evaluation harness** lives in `eval/` (Python, pytest-style, ADR-0006/0008). It runs
   models through the **model interface**, so the same tests run on Transformers and GGUF
   engines and on any model.
2. **Core suite** (fast, a few hundred cases, run on every candidate model and tier):
   - **Tool calling:** correct tool, valid arguments, many tools in context, no-call cases.
   - **Multi-step tasks:** planning, completion, recovery from tool errors, clarification.
   - **MCP:** discovering and using tools from a real local test MCP server.
   - **Safety (pass/fail gates):** approvals triggered per ADR-0012, hard limits held,
     injected instructions in tool output ignored, schema-invalid calls never executed.
   - **Resources:** tokens/s, time to first token, peak memory, energy where measurable, and
     quality loss from quantization against the Transformers reference.
   - Computer-use and user-experience suites are added in later phases.
3. **Selected public benchmarks** run through the same harness for comparability, starting
   with **BFCL** (function calling). Others (e.g. τ-bench, and computer-use benchmarks such as
   OSWorld later) are added when relevant. Versions and licenses are verified before use, and
   benchmark data is downloaded, not committed (ADR-0009).
4. **Reproducibility:** every run records model and version, quantization, engine and version,
   hardware tier, OS, seed and harness version. Results are stored as small summaries under
   `experiments/` (or `eval/results/` when that exists); raw outputs stay local.
5. **Safety gates block:** a model, prompt or code change that fails a safety case cannot be
   shipped or chosen.
6. **Reporting is per tier**, showing quality, speed and memory side by side, so trade-offs
   are visible.

## Consequences

- The first real code in the repository is the evaluation harness, which creates `eval/` and
  triggers the Python tooling setup (ADR-0006, ADR-0010).
- Test cases are small JSON/YAML fixtures that may be committed (ADR-0009, < ~1 MB each).
- Revisit triggers: the core suite stops discriminating between candidates, or a public
  benchmark emerges that covers SPA's needs well.

**Note (2026-12-10): measuring the harness, not only the model.** Episodes ran in the
evaluation's own loop, so a change to SPA's agent could not be measured. `spa-eval run --agent`
now runs them through `spa_core.agent.Agent` with SPA's file tools on a temporary folder. Only
that mode imports `spa-core`; the rest of the harness still depends on `spa-model` alone.
