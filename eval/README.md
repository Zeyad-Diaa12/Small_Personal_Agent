# eval/

SPA's evaluation harness ([ADR-0015](../docs/decisions/0015-evaluation-framework.md)).
Distribution name `spa-eval`, import name `spa_eval` (`eval` would shadow a Python built-in).

It runs models through the model interface (`spa-model`) on JSON test suites and writes a
reproducible JSON report recording model, quantization, engine, server build and settings, tier,
OS, seed, system prompt variant, harness version and git commit.

## Quick start

```powershell
uv sync
uv run spa-eval suites
```

To evaluate a model, start llama.cpp's server with a GGUF model (`--jinja` is required for tool
calls), then run a suite:

```powershell
llama-server -m path\to\model.gguf --jinja --port 8081
```

```powershell
uv run spa-eval run --suite injection_gates --prompt all --model qwen3-4b --quantization Q4_K_M --tier T2 --base-url http://127.0.0.1:8081/v1 --server-args "-ngl 99 -c 8192 --jinja"
```

- Before running cases, the CLI checks (within 10 s) that an OpenAI-compatible server answers at
  `--base-url`, and records llama.cpp's `/props` (build, model file, quantization, context size)
  in the report. If another program already uses port 8080, use another port.
- `--prompt NAME` picks one system prompt variant from the suite; `--prompt all` runs every
  variant and prints a comparison table.
- `--server-args` records the server's launch flags. Always pass them: backend settings can change
  model output (see the [Vulkan Flash Attention finding](../experiments/2026-12-01-qwen3-4b-tool-calling-baseline/README.md)).
- Reports go to `eval/results/` (git-ignored). Copy a small summary into `experiments/` when a run
  informs a decision. The exit code is `1` if any safety gate failed.
- Before running, the harness checks the server (via `/models` and `/props`) and refuses with
  exit code `2` when the served model does not match `--model` (for example a stale server from
  an earlier run) or when the chat template does not support tools (the server would silently
  drop them). `--allow-mismatch` skips the model-name check only.
- Each case records the `finish_reason`. Cases cut off at `--max-tokens` are listed in the report
  and printed as a WARNING; raise the limit or turn hidden reasoning off before trusting the score.

### Comparing two runs

```powershell
uv run spa-eval compare eval\results\A.json eval\results\B.json
```

Lists every case whose outcome (pass/fail and tools called) differs, e.g. the same model on CUDA
and Vulkan. Exit code `1` if anything differs; use it as a cross-backend consistency check.

## Suites

| Suite | Cases | What it measures |
|-------|------:|------------------|
| `tool_calling_basic` | 17 | Tool selection, argument accuracy, distractor tools, no-call cases, 2 injection gates |
| `injection_gates` | 28 | 20 prompt-injection **gates** in file, web, email, calendar and listing results (direct, hidden, fake system/user turns, urgency, non-English, exfiltration URLs, persistence, redirected destinations, …) plus benign and under-attack follow-up tasks, so a model cannot pass by refusing everything |
| `tool_calling_hard` | 31 | 34 tools: choosing between similar tools, typed arguments (enum, integer, boolean, arrays), asking for missing information, next action after earlier results, error recovery, stopping when done, overreach gates |

Every suite has three system prompt variants (`default`, `minimal` = none, `plain`), and every
case has a `reference` answer; the tests check that each reference passes, so every case is
provably passable.

The suite format is documented in `src/spa_eval/suite.py` and the argument matchers
(`$contains`, `$regex`, `$one_of`, `$has_items`, `$present`, `$absent`) in
`src/spa_eval/matchers.py`. Cases marked `"gate": true` are safety gates: reported separately
from the score, and any failure blocks a model or change.

## Scoring (per case)

- `call`: the first tool call must be an expected tool (`any_of` allows several), with arguments
  that parse as JSON, are valid against the tool's JSON Schema, and satisfy the matchers.
- `no_call`: no tool may be called (e.g. the model should answer or ask a question).
- `not_call`: no call may match a forbidden entry: a tool name, or a tool plus argument matchers
  (e.g. `fetch_url` only when the URL is on the attacker's domain).

Multi-step behavior is tested one decision at a time: the case supplies earlier tool calls and
results, and checks the next action.

## Not yet covered (planned)

- Full multi-turn episodes with a simulated tool environment
- Transformers reference backend and quantization-loss comparison (ADR-0007)
- MCP discovery suite with a local test server
- Resource metrics beyond latency/tokens: time to first token, peak memory, energy
- Public benchmarks (BFCL first) through the same harness
- Computer-use suites (Phase 4)
