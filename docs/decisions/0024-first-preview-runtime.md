# ADR-0024: Runtime choices for the first preview (core + companion)

- **Status:** Accepted
- **Date:** 2026-12-01
- **Deciders:** maintainer
- **Related:** [ADR-0006](0006-languages-and-python-tooling.md), [ADR-0007](0007-inference-engine.md) §1, [ADR-0008](0008-monorepo.md), [ADR-0012](0012-permission-approval-policy.md), [ADR-0013](0013-agent-event-contract.md), [ADR-0014](0014-companion-ui-tauri.md) §5, [ADR-0016](0016-agent-loop-architecture.md), [ADR-0018](0018-memory-design.md), [ADR-0020](0020-packaging-distribution.md), [ADR-0022](0022-eval-harness-dependencies.md)

## Context

The goal is a first version the user can try as soon as possible, used through the companion
(not a CLI), even with parts missing. Building it needs choices the earlier ADRs left open:
how the core runs the model (ADR-0007 §1), which WebSocket implementation serves ADR-0013,
where the core keeps its files, and the companion's build tooling (ADR-0014 §5).

## Options considered

1. **Model access from the core:** (a) `llama-cpp-python` bindings in-process; (b) the core
   starts and supervises `llama-server` and talks to it through `spa-model`'s OpenAI-compatible
   backend. (b) is what the whole eval harness already uses, needs no compiler on Windows, and a
   model crash cannot take the core down.
2. **WebSocket server:** (a) write one on the standard library; (b) `websockets` (BSD-3-Clause,
   no dependencies, asyncio, supports checking the `Origin` header and size limits). Writing a
   protocol implementation ourselves is a security risk for no gain.
3. **Companion front end:** (a) plain TypeScript + canvas with Vite; (b) React; (c) Svelte 5.
   The chat, approval cards and settings are real UI with state, where a framework saves work.
   Svelte compiles to plain JavaScript with a very small runtime, which suits the ADR-0014 §3
   memory target better than React; it is MIT-licensed.

## Decision

1. **Core package** `packages/spa-core` (Python, ADR-0006), with a `spa-core` entry point. It
   holds the controller (ADR-0016), the permission policy (ADR-0012), built-in tools, the MCP
   client (`mcp`, already accepted in ADR-0022), memory (stdlib `sqlite3`, ADR-0018) and the
   ADR-0013 server.
2. **Model:** the core starts `llama-server` as a child process on a random `127.0.0.1` port,
   checks the model file, waits until it is ready, and stops it on exit (option 1b). The model
   (Qwen3.5 or Gemma 4 working models) is chosen in settings; switching restarts the server.
3. **Runtime dependency:** `websockets` (BSD-3-Clause) for the ADR-0013 transport. All
   ADR-0013 rules apply: `127.0.0.1` only, random port, token in the first message, origin
   allowlist, size and rate limits.
4. **Files:** everything under the user's local app-data folder (`%LOCALAPPDATA%\SPA` on
   Windows): `connection.json` (port and token, current user only), `config.json`,
   `audit.jsonl` (ADR-0012), `memory.db` (ADR-0018). Nothing is written elsewhere except by
   tools the user approves.
5. **Companion tooling:** Tauri 2 (MIT/Apache-2.0), pnpm, Vite, TypeScript and Svelte 5
   (MIT/Apache-2.0); the character is drawn on a canvas, the rest is Svelte components;
   `svelte-check` for type checks, `cargo fmt` and `cargo clippy` for Rust.
   The front-end dependency list goes in the companion README, with licenses.
6. **Starting:** in the preview, the companion starts the core (`uv run spa-core`) if no core
   is listening, and stops it on exit. The frozen sidecar and installer of ADR-0020 come later.
7. **Preview scope:** chat with the agent through the companion, real file tools and web
   fetch/search through the permission policy with approval cards, audit log, kill switch,
   user-configured MCP servers, a simple memory (notes the user can view and delete), and
   settings (model, tools, MCP servers, permissions). Not in the preview: computer use (since
   added, see ADR-0026), vector search in memory, installer, auto-start, macOS/Linux.

## Consequences

- The core reuses `spa-model` unchanged; the eval harness and the agent run models the same way.
- Users need `llama-server` and a GGUF file locally for the preview; the companion settings say
  where. Downloading models from the app comes with ADR-0020.
- Developers need Rust (rustup) and the MSVC build tools to build the companion.
- Runtime dependencies of `spa-core`: `websockets` (BSD-3-Clause), plus `jsonschema` and `mcp`
  with their transitive packages as already listed in ADR-0022. The companion's front-end and
  Rust dependencies are listed in `companion/README.md`.
- Supersedes nothing; it settles ADR-0007 §1 for the core and ADR-0014 §5.
