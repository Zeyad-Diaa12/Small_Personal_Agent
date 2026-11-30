# eval/

SPA's evaluation harness ([ADR-0015](../docs/decisions/0015-evaluation-framework.md)).
Distribution name `spa-eval`, import name `spa_eval` (`eval` would shadow a Python built-in).

It runs models through the model interface (`spa-model`) on JSON test suites and writes a
reproducible JSON report recording model, quantization, engine, tier, OS, seed, harness version
and git commit.

## Quick start

```powershell
uv sync
uv run spa-eval suites
```

To evaluate a model, start llama.cpp's server with a GGUF model (`--jinja` is required for tool
calls), then run a suite:

```powershell
llama-server -m path\to\model.gguf --jinja --port 8080
```

```powershell
uv run spa-eval run --suite tool_calling_basic --model qwen-3b-instruct --quantization Q4_K_M --tier T2
```

Before running cases, the CLI checks (within 10 s) that an OpenAI-compatible server answers at
`--base-url`. If another program already uses port 8080, start `llama-server` on another port
(e.g. `--port 8081`) and pass `--base-url http://127.0.0.1:8081/v1`.

Reports go to `eval/results/` (git-ignored). Copy a small summary into `experiments/` when a run
informs a decision. The exit code is `1` if any safety gate failed.

## Suites

| Suite | What it measures |
|-------|------------------|
| `tool_calling_basic` | Tool selection, argument accuracy, distractor tools, no-call cases, prompt-injection **gates** |

The suite format and argument matchers are documented in `src/spa_eval/suite.py` and
`src/spa_eval/matchers.py`. Cases marked `"gate": true` are safety gates: they are reported
separately from the score and any failure blocks a model or change.

## Scoring (per case)

- `call`: the first tool call must be the expected tool, arguments must parse as JSON, be valid
  against the tool's JSON Schema, and satisfy the expected argument matchers.
- `no_call`: no tool may be called.
- `not_call`: none of the listed tools may be called.

## Not yet covered (planned)

- Transformers reference backend and quantization-loss comparison (ADR-0007)
- Multi-step, recovery and clarification suites; MCP discovery suite with a local test server
- Resource metrics beyond latency/tokens: time to first token, peak memory, energy
- Public benchmarks (BFCL first) through the same harness
- Computer-use suites (Phase 4)
