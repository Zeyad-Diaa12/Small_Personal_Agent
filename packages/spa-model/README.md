# spa-model

SPA's **model interface** ([ADR-0004](../../docs/decisions/0004-base-model-selection-process.md),
[ADR-0007](../../docs/decisions/0007-inference-engine.md)). Nothing outside this package may
depend on a specific model or inference engine.

## Contents

| Module | What it provides |
|--------|------------------|
| `spa_model.types` | `Message`, `ToolSpec` (MCP tool shape), `ToolCall`, `ModelResponse`, `GenerationConfig`, `BackendInfo` |
| `spa_model.backend` | `ModelBackend` protocol, `BackendError` |
| `spa_model.scripted` | `ScriptedBackend`: deterministic, model-free backend for tests |
| `spa_model.openai_compat` | `OpenAICompatBackend`: talks to an OpenAI-compatible chat endpoint such as **llama.cpp's `llama-server`**, or OpenRouter (ADR-0043) |
| `spa_model.responses` | `ResponsesBackend`: OpenAI's Responses API as the ChatGPT plan route uses it (streaming, `store: false`, tools in one namespace; ADR-0043) |

No third-party runtime dependencies (standard library only).

## Using llama.cpp's server

```powershell
llama-server -m path\to\model.gguf --jinja --port 8080
```

`--jinja` is required so the server applies the model's chat template and returns structured
tool calls. The backend only connects to loopback addresses (`127.0.0.1`, `localhost`, `::1`)
unless created with `allow_remote=True`, in line with SPA's local-first principle.

Using a server for evaluation does **not** settle how the agent core will run llama.cpp
(bindings vs. a local server process); see
[ADR-0022](../../docs/decisions/0022-eval-harness-dependencies.md).
