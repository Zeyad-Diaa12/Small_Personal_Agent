# Architecture

How SPA's code is organised and how a request flows through it. The rules behind this layout
are in [ADR-0025](decisions/0025-code-structure-and-layering.md).

## Processes

```
┌──────────────────────────┐   JSON-RPC 2.0 over ws://127.0.0.1   ┌───────────────────────────┐
│ companion (Tauri)        │ ◄──────────────────────────────────► │ spa-core (Python)         │
│ Rust shell + Svelte UI   │   token, origin check (ADR-0013)     │ agent, tools, policy      │
│ starts and stops core    │                                      │ starts llama-server       │
└──────────────────────────┘                                      └─────────────┬─────────────┘
                                                                                │ HTTP (localhost)
                                                                  ┌─────────────▼─────────────┐
                                                                  │ llama-server (llama.cpp)  │
                                                                  └───────────────────────────┘
```

The companion only shows what the core reports and sends the user's commands (honest
companion, ADR-0021). The core is the single source of truth.

## Capability Map (Conceptual Roles vs. Code)

SPA targets 8–16 GB consumer PCs (ADR-0003), so logical capabilities share one process and
avoid loading extra models unless needed:

| Capability | Backing implementation | Where it lives |
|---|---|---|
| **SPA Runtime** | Hardware-aware local llama.cpp + optional cloud models, policy & undo journal | `runtime/`, `policy/`, `tools/changes.py` |
| **SPA Core & Vision** | Active 2B–9B GGUF model + on-demand `mmproj` vision projector (ADR-0030) | `runtime/llama.py`, `agent/` |
| **SPA Context Engine** | Prompt assembly, token budgets, compaction, folding, memory & recall | `agent/context_pipeline.py`, `agent/prompt.py`, `storage/memory.py` |
| **SPA Reflex / Expert / Skill Compiler** | Deterministic fast-path, on-demand escalation, and error/skill learning *(planned, Phase 5 & 8)* | Extends `agent/` (`step_executor.py`, `guards.py`, future `learning/`) |

## Core: `packages/spa-core/src/spa_core/`

Layers from top to bottom. A module imports only from its own layer or the layers below.

| Layer | Package | What lives there |
|---|---|---|
| entry | `cli.py`, `__main__.py` | `spa-core` command: parses arguments, runs `Application` |
| composition root | `app.py` | `Application`: builds every service once and wires them together |
| transport | `api/` | `server.py` WebSocket transport, `handlers.py` facade, `routers/` domain RPC routers (`agent_rpc`, `settings_rpc`, `memory_rpc`, `model_rpc`, `capabilities_rpc`), `connection.py` |
| application services | `services/` | `model_service.py` (local/cloud switching, catalog, vision), `setup_service.py` (downloads & speed tests), `mcp_service.py` (MCP lifecycle, secrets, OAuth, cua-driver), `skill_service.py`, `browser_service.py` |
| behaviour | `agent/` | `controller.py` (lifecycle & loop), `state.py` (`SessionState`, `TaskRun`), `guards.py` (`LoopGuard`), `step_executor.py` (`StepExecutor`), `context_pipeline.py` (`ContextPipeline`), `approvals.py`, `context.py` (context budget & folding, ADR-0037), `pieces.py` (`read_more`, ADR-0037), `compaction.py`, `recall.py` (ADR-0034), `tool_finder.py` (`find_tools`, ADR-0029), `skills.py` (ADR-0032), `prompt.py`, `events.py`, `chats.py`, `report.py` and `undo.py` (ADR-0045) |
| capabilities | `tools/` | `base.py` (`Tool`, risks, schema helpers), `registry.py`, `changes.py` (file changes through the Recycle Bin, recorded for Undo task, ADR-0045), `builtin/` (one module per tool family; `browser.py` drives SPA's browser, ADR-0040) |
| | `integrations/` | `mcp.py`: tools from MCP servers, on this computer or remote; `mcp_oauth.py`: signing in to them (ADR-0031); `cua.py`, `cua_tools.py` and `cua_grounding.py`: computer use through cua-driver (bundled by the installer, ADR-0039), its tool catalog, and grounding actions in what a window shows (ADR-0026, ADR-0029, ADR-0035); `private_windows.py`: windows that are off-limits; `recycle_bin.py`: the Windows Recycle Bin (ADR-0045); `win32_ui.py`: a window's classic controls as the window manager shows them, for dialogs that block the driver and classic tabs (ADR-0038); `browser/`: SPA's own browser through Playwright, its profile and the page reader (ADR-0040); `installed.py` finds Edge, Chrome and Brave and names SPA's profile for each (ADR-0042) |
| | `policy/` | `types.py` (`Decision`, `PolicyContext`, `PolicyRule`), `rules.py` (ordered `RULES`), `engine.py` (`decide`), `paths.py` (secret and off-limits paths), `grants.py`, `private_text.py` (the user's own data in a call, ADR-0041), `danger.py` (re-exports page signals from `shared/`) |
| infrastructure | `runtime/` | `llama.py` (`LlamaServer`), `cloud.py` and `chatgpt_auth.py` (cloud models the user chose: OpenRouter and the ChatGPT plan, ADR-0043), `hardware.py` (probes), `profiles.py` (the model catalog, where each model runs here, vision projectors and their memory cost), `downloads.py` (checked downloads the user asked for, ADR-0030), `gguf.py`, `sizing.py`, `devices.py` and `benchmark.py` (model sizing from the file, GPUs, the speed test, ADR-0033) |
| | `storage/` | `audit.py` (`AuditLog`), `memory.py` (the user's profile and saved facts, ADR-0036), `chats.py` (`ChatStore`: past chats and their recall index, ADR-0034), `secrets.py` (`SecretStore`: MCP keys and sign-ins, encrypted, ADR-0031), `skills.py` (`SkillStore`: the user's skills, ADR-0032) |
| foundation | `config/`, `shared/` | `config/`: `settings.py` (typed settings), `store.py` (data folder, `config.json`). `shared/`: pure leaf utilities with no upward imports (`paths.py`, `urls.py`, `text.py` tag shielding & clipping, `clock.py`, `page_signals.py`). |

### A request, end to end

1. The companion sends `instruction.submit`. `api/server.py` authenticates the connection and
   calls the handler in `api/handlers.py`, which calls `Agent.submit`.
2. `agent/controller.py` starts a task thread:
   - It builds the system prompt (`agent/prompt.py`).
   - It fits the request into the context window (`agent/context.py`), folding older steps of a long task and keeping big input aside (`agent/pieces.py`).
   - It asks the model (`spa_model` backend served by `runtime/llama.py`, or the cloud model the user chose through `runtime/cloud.py`).
3. For each tool call the model proposes, the controller:
   - checks the arguments against the tool's schema;
   - asks `policy.decide` whether to allow, ask or deny;
   - when the answer is "ask", opens an approval card (`agent/approvals.py`) and waits for
     the user;
   - runs the tool and writes every step to the audit log (`storage/audit.py`).
4. Every step is emitted as an event (`tool.started`, `approval.requested`,
   `task.completed`, …). The companion turns these events into what the character does.
5. On the way out, `agent/chats.py` stores the events the chat shows with the open chat
   (`storage/chats.py`, which also indexes their text for recall), and the agent's clipped
   history after each task. In a summarized chat, `agent/recall.py` searches that index for the
   parts the model only has a summary of (wired to the open chat in `app.py`). The companion builds
   its transcript with one reducer (`core/transcript.ts`) for live events and for a reopened
   chat's stored events alike.

## Companion: `companion/`

| Folder | What lives there |
|---|---|
| `src/main.ts` | Mounts the companion window, or the settings window for `#settings` |
| `src/windows/` | `CompanionWindow.svelte`, `SettingsWindow.svelte`: composition only |
| `src/core/` | `client.svelte.ts` (WebSocket + JSON-RPC), `types.ts`, `errors.ts` |
| `src/platform/` | `window.ts`: typed wrappers for the Rust commands |
| `src/features/character/` | sprite, speech bubble, chat badge, menu, gestures, sleep |
| `src/features/chat/` | chat panel, messages, tool steps, approval card, task report with Undo task (`TaskReport`), composer, past chats (`ChatHistory`) |
| `src/features/settings/` | settings shell, one component per page, form controls |
| `src/ui/` | shared widgets: `Icon`, `RichText` |
| `src/styles/` | design tokens and base CSS |
| `src-tauri/src/` | `lib.rs` (builds the app), `core_process.rs`, `placement.rs`, `input.rs`, `windows.rs`, `tray.rs` |
| `art/` | the sprite generator: `character/` package, props, `generate.py` |

## How to add…

- **A built-in tool:**
  1. Add a function and a `tool(...)` entry to the right module in `tools/builtin/`, or create
     a new module and add it to `builtin_tools()`.
  2. Give it an honest `risk`. For paths, fill `reads`/`writes` so the policy can check them.
  3. Add a test for its risk and its result.
- **An RPC method:**
  1. Add the service method where the behaviour lives.
  2. Register a thin handler in `api/handlers.py`.
  3. Add a call in the companion's `core/` (or the feature that uses it).
- **A settings field:**
  1. Add it to `config/settings.py`, with validation in `from_dict` / `__post_init__`.
  2. Add the control to the matching page in `features/settings/pages/`.
- **A settings page:** add a component in `features/settings/pages/` and an entry in the
  settings shell's page list.
- **A character animation:**
  1. Add a state function to `art/character/states.py` and list it in `STATES`.
  2. Run `python generate.py`.
  3. Use the new animation name in `features/character/`. It must be driven by a real event or
     by the user's own input (ADR-0021).
