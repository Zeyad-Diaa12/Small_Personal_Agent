# ADR-0025: Code structure and layering

- **Status:** Accepted
- **Date:** 2026-12-01
- **Related:** [ADR-0006](0006-languages-and-python-tooling.md), [ADR-0008](0008-monorepo.md),
  [ADR-0010](0010-ci-type-checking-pre-commit.md), [ADR-0013](0013-agent-event-contract.md),
  [ADR-0016](0016-agent-loop-architecture.md), [ADR-0024](0024-first-preview-runtime.md);
  [docs/architecture.md](../architecture.md)

## Context

The first preview grew quickly, and several modules mixed unrelated concerns:
- `spa_core/tools.py` held the tool type, every built-in tool, the SSRF guard and the list of
  tools.
- `main.py` held the wiring, 17 RPC handlers and the CLI.
- `agent.py` held the loop, approvals, the context budget and the prompt.
- On the companion side, `Companion.svelte` had about 840 lines and `lib.rs` mixed five
  concerns.

The result was hard to read, review and extend, and each new feature (more tools, computer use,
chat history, appearance) would have grown the same files. CI also never checked `companion/`.

## Options considered

### Option A — Keep flat modules, split only the largest files
- Pros: smallest change.
- Cons: no rule for where new code goes, so the same problem comes back with the next feature.

### Option B — Layered packages with a composition root
- Pros:
  - Each package has one job and a public API in its `__init__`.
  - Dependencies point one way.
  - A new tool, RPC method or settings page has an obvious home.
- Cons: more files, and one large mechanical move.

### Option C — A plugin framework (entry points, dependency-injection container)
- Pros: very flexible.
- Cons: indirection and a dependency SPA does not need yet. ADR-0016 already rejects agent
  frameworks for the same reason.

## Decision

Option B.

1. **Core layers** (`packages/spa-core/src/spa_core/`). Imports only point down this list:

   | Layer | Packages |
   |---|---|
   | entry | `cli.py`, `__main__.py` |
   | composition root | `app.py` (`Application`) |
   | transport | `api/` (`EventServer`, `RpcHandlers`, `connection.json`) |
   | behaviour | `agent/` (controller, approvals, context budget, prompt, events) |
   | capabilities | `tools/` (base, registry, `builtin/`), `integrations/` (MCP), `policy/` |
   | infrastructure | `runtime/` (llama-server, hardware, profiles), `storage/` (audit, notes) |
   | foundation | `config/` (settings and the data folder), `spa_model` |

   `tools/` and `policy/` sit on the same level: the policy reads a tool's `spa` block, and
   tools never import the policy. Where a lower layer needs something from a higher one, it
   declares a small `Protocol` or takes a callable (for example, `api/handlers.py` declares
   the services it needs instead of importing `Application`).
2. **Only `Application` constructs services.** Every other class gets its collaborators
   through its constructor (plain dependency injection, no container). RPC handlers are thin:
   they check parameters and call one service.
3. **Public API per package.** Code outside a package imports from the package's `__init__`
   or from a named public module, never a `_private` name. Modules aim for at most about 300
   lines.
4. **Companion** (`companion/src/`):
   - `windows/` holds the two window roots and only composes.
   - `core/` is the core connection and agent state, with no UI.
   - `platform/` holds typed wrappers for Tauri commands.
   - `features/{character,chat,settings}` hold the UI by feature.
   - `ui/` holds shared widgets; `styles/` holds tokens and base CSS.

   The Rust shell (`src-tauri/src/`) has one module per concern: core process, window
   placement, input, windows and tray. `lib.rs` only builds the app. The art generator
   (`companion/art/`) is a `character/` package (palette, parts, poses, states, bed) plus
   props and the CLI.
5. **Documentation:**
   - Every folder, including each Python subpackage and test folder, has a short README
     (AGENTS.md §4).
   - `docs/architecture.md` shows the layers, the entry points, the event flow, and how to
     add a tool, an RPC method, a settings page or an animation.
6. **CI** checks the companion too (see the ADR-0010 note): svelte-check, a Vite build,
   `cargo fmt --check` and `cargo clippy`.

## Consequences

- Phase 1 moves code without changing behaviour. Event names, RPC methods and the
  `Agent(...)` constructor stay the same, and the existing tests pass unchanged apart from
  their imports.
- New features land in their own modules: new tools in `tools/builtin/`, computer use in
  `integrations/`, chat history in `storage/` and the chat feature.
- Moving code between layers is now a visible design change. If a lower layer needs
  something from a higher one, that is a sign to pass a callable in, not to import upward.
- Revisit triggers:
  - A second process, besides the companion, needs the core's services. That might call for
    a service API.
  - Plugins from third parties become a goal (Option C).

**Note (2026-12-06): `shared/` foundation leaf and CI boundary checks.** As built-in tools and
integrations grew (ADR-0031–ADR-0045), a few pure helpers (`shield`, `host_of`, `is_inside`,
`normalize`, web-page signal classifiers) ended up inside `policy/` and `tools/builtin/`, which
pulled lateral imports from `tools/` into `policy/` and from `integrations/` into
`tools/builtin/`. Pure zero-dependency helpers now live in a bottom foundation package,
`spa_core.shared/` (`paths`, `urls`, `text`, `clock`, `page_signals`), which imports nothing
else in `spa_core`. An offline AST test (`packages/spa-core/tests/test_architecture.py`) now
enforces the layer ranks, forbids `tools → policy` and `integrations → tools.builtin` imports,
blocks cross-package `_private` imports, and checks that every source directory has a
`README.md`.

**Note (2026-12-06): `services/` layer and focused RPC routers.** As `app.py` grew past 1,000
lines, its domain orchestration moved into `spa_core.services/` (`model_service`,
`setup_service`, `mcp_service`, `skill_service`, `browser_service`) positioned between `agent/`
and `api/`. `app.py` returns to being a composition root, and `api/handlers.py` delegates to
domain routers in `api/routers/`, each declaring only the narrow `Protocol` it needs.
