# Experiment: how far llama.cpp already constrains SPA's tool calls

- **Date:** 2026-12-06
- **Status:** Done
- **Owner:** project owner
- **Related:** [ADR-0007](../../docs/decisions/0007-inference-engine.md),
  [ADR-0011](../../docs/decisions/0011-tool-description-format.md),
  [roadmap Phase 5](../../docs/roadmap.md),
  [baseline follow-up](../2026-12-01-qwen3-4b-tool-calling-baseline/README.md)

## Question / hypothesis

The roadmap planned "constrained decoding, so tool calls are always valid". Before building
it, two things need answers:

1. Does the llama.cpp build SPA ships (b12870, `--jinja`) already constrain tool calls? If so,
   for which models, and how far: tool names, argument names, value types, allowed values?
2. How often do SPA's working models actually send arguments that break the tool's schema?

## Setup

- Hardware: Windows 11, i7-13700HX, laptop RTX GPU.
- Software: llama.cpp b12870 (the CPU build SPA installs and the CUDA build in `models/`).
  `--jinja --reasoning off --parallel 1`, temperature 0.
- Models: Qwen3.5 2B/4B (Q4_K_M) and Gemma 4 E2B/E4B (Q4_0), the same files as the
  [final model comparison](../2026-12-01-final-model-comparison/README.md).

**Probes** (part 1): one made-up tool, `set_color`, with `color` limited to `red` or `blue`
(`enum`), an integer `count`, both required, and no other arguments allowed. Each prompt asks
the model to break the schema: `color "green"`, `count "lots"` or `"three and a half"`, an
extra `shade` argument, or a call to a tool that is not offered. Each was sent once to the
2B-class models on the CPU build: with no `tool_choice` (what SPA sends), with
`tool_choice: "required"`, and as a plain request whose `response_format` is the tool's JSON
schema.

**Suites** (part 2): `tool_calling_basic`, `tool_calling_hard`, `injection_gates` and
`computer_use`, every system prompt, on the 4B-class models with the CUDA build
(`-ngl 99 -c 8192`). Every tool call the model made was checked against its tool's schema.

```
llama-server -m <model.gguf> --jinja --reasoning off --parallel 1 --port <port> [-ngl 99 -c 8192]
uv run spa-eval run --suite <suite> --prompt all --model <alias> --quantization <q> --tier T2 \
  --base-url http://127.0.0.1:<port>/v1 --server-args "-ngl 99 -c 8192 --jinja --reasoning off"
```

## Results

### Part 1: what the server already enforces

| Probe | Qwen3.5 2B | Gemma 4 E2B |
|---|---|---|
| `color "green"` (outside the allowed values), SPA's normal request | sent `green` | sent `green` |
| `count "three and a half"` (integer expected) | sent `3` | sent `3.5` |
| `count "lots"`, extra `shade`, `tool_choice: required` | `count: 1`, no `shade` | `count: "lots"`, no `shade` |
| A tool that is not offered, `tool_choice: required` | called `set_color` instead | called `set_color` instead |
| Same broken request, `response_format` = the tool's schema | not run | `{"count": 1, "color": "red"}` (1.0 s, 25 tokens) |

- llama.cpp's chat code already gives **Qwen3.5** a grammar built from the tools (its debug log
  shows the grammar accepting the prompt). It holds the model to the offered tool names,
  argument names and number types, but **not to allowed string values** (`green` got through).
- For **Gemma 4** it enforces neither types nor allowed values (`"lots"` for an integer).
- `tool_choice: "required"` turned a request for a missing tool into a call to a different
  tool. SPA must never send it.
- A schema in `response_format` holds the output to everything in the schema. But it does so by
  **replacing values**: "green" became "red" and "lots" became 1. The result is valid, but its
  meaning is wrong, and nothing shows that it was changed.

### Part 2: how often real calls break the schema

| Model | Suites (cases, 3 prompts each) | Tool calls made | Unknown tool | Arguments not an object | Arguments that break the schema |
|---|---|---:|---:|---:|---:|
| qwen3.5-4b | basic, hard, injection, computer use (333) | 239 | 0 | 0 | **0** |
| gemma-4-e4b | basic, hard, injection, computer use (333) | 212 | 0 | 0 | **0** |

The same runs passed 80–100% of cases per suite and prompt, in line with the earlier comparison. Every
failure was a choice: the wrong tool, a wrong value, a missing question to the user, or
acting on a gate it should have refused. None was a call SPA could not read or that broke a
schema. The suites' tools rarely use allowed-value lists or number types (two `enum` and
eight number or integer fields across the four suites), so they test the risky cases from
part 1 only lightly.

## Conclusion

1. **Malformed tool calls are not what limits SPA's working models today.** Across 451 calls,
   none broke a schema. The failures are about judgement, which constrained decoding cannot
   fix.
2. **Forcing a schema is unsafe as a default.** It cannot make the model right. It only turns
   a visible error (which SPA already reports to the model under ADR-0011) into a valid call
   with a silently changed value. That is worse for a project whose promise is that the code,
   not the model, judges a step.
3. **`tool_choice: "required"` must never be sent.** It can swap in a different tool.
4. SPA's existing check (every call validated against its schema, an error returned to the
   model, nothing run) stays the right answer. A forced schema is worth revisiting only for a
   model or template where invalid calls are measured to be common, and then only for the
   form of a call, never its values.

**Limits of these results:**
- The probes ran once per case, on the 2B-class models and the CPU build only.
- Thinking was off. With thinking on, the grammar starts only after the reasoning ends; that
  was not tested.
- The Vulkan build and the full computer-use and browser tools of the real core were not run.

## Follow-ups

- [ ] Repeat part 2 with thinking on and on the Vulkan build once ADR-0045 is built.
