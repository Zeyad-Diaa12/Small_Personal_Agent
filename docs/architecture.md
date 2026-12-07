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
| **SPA Context Engine** | Prompt assembly, token budgets, compaction, folding, memory & recall | `agent/context_pipeline.py`, `agent/prompt.py`, `storage/memory/` |
| **SPA Reflex & Skill Compiler** | Deterministic step verification, error recovery, selective post-task reflection, and quarantined Markdown skill drafting/patching (ADR-0046–0048) | `agent/verifier.py`, `agent/recovery.py`, `agent/learning/`, `storage/skill_drafts.py` |

## Core: `packages/spa-core/src/spa_core/`

Layers from top to bottom. A module imports only from its own layer or the layers below.

| Layer | Package | What lives there |
|---|---|---|
| entry | `cli.py`, `__main__.py` | `spa-core` command: parses arguments, runs `Application` |
| composition root | `app.py` | `Application`: builds every service once and wires them together |
| transport | `api/` | `server.py` WebSocket transport, `handlers.py` facade, `routers/` domain RPC routers (`agent_rpc`, `settings_rpc`, `memory_rpc`, `model_rpc`, `capabilities_rpc`, `learning_rpc`), `connection.py` |
| application services | `services/` | `model_service.py` (local/cloud switching, catalog, vision), `setup_service.py` (downloads & speed tests), `mcp_service.py` (MCP lifecycle, secrets, OAuth, cua-driver), `skill_service.py`, `browser_service.py`, `learning_service.py` (draft/suggestion approvals, episodes, skill rollback) |
| behaviour | `agent/` | `controller.py` (lifecycle & loop), `state.py` (`SessionState`, `TaskRun`, `StepTrace`), `guards.py` (`LoopGuard`), `step_executor.py` (`StepExecutor`), `verifier.py` (post-step checks, ADR-0046), `recovery.py` (error classification & past-fix advisor, ADR-0046), `learning/` (`trace.py`, `gate.py`, `reflector.py`, `distiller.py`, `coordinator.py`, ADR-0047–0048), `context_pipeline.py` (`ContextPipeline`), `approvals.py`, `context.py` (context budget & folding, ADR-0037), `pieces.py` (`read_more`, ADR-0037), `attachments.py` (images and files attached to a message, ADR-0049), `compaction.py`, `recall.py` (ADR-0034), `tool_finder.py` (`find_tools`, ADR-0029), `skills.py` (ADR-0032), `prompt.py`, `events.py`, `chats.py`, `report.py` and `undo.py` (ADR-0045) |
| capabilities | `tools/` | `base.py` (`Tool`, risks, schema helpers), `registry.py`, `changes.py` (file changes through the Recycle Bin, recorded for Undo task, ADR-0045), `builtin/` (one module per tool family; `browser/` subpackage drives SPA's browser, ADR-0040) |
| | `integrations/` | `mcp.py`, `mcp_oauth.py` (ADR-0031); `cua/` (`driver.py`, `diffing.py`, `predicates.py`, `schema.py`, `constants.py`), `cua_tools.py`, `cua_grounding.py` (computer use through cua-driver, ADR-0026, ADR-0029, ADR-0035, ADR-0039); `private_windows.py`; `recycle_bin.py` (ADR-0045); `win32_ui.py` (ADR-0038); `browser/` (`session.py`, `reader.py`, `installed.py`, `cookies.py`, ADR-0040, ADR-0042, ADR-0050) |
| | `policy/` | `types.py` (`Decision`, `PolicyContext`, `PolicyRule`), `rules.py` (ordered `RULES`), `engine.py` (`decide`), `paths.py` (secret and off-limits paths), `grants.py`, `private_text.py` (the user's own data in a call, ADR-0041), `danger.py` (re-exports page signals from `shared/`) |
| infrastructure | `runtime/` | `llama.py` (`LlamaServer`), `cloud.py` and `chatgpt_auth.py` (cloud models the user chose: OpenRouter and the ChatGPT plan, ADR-0043), `hardware.py` (probes), `profiles.py` (the model catalog, where each model runs here, vision projectors and their memory cost), `downloads.py` (checked downloads the user asked for, ADR-0030), `gguf.py`, `sizing.py`, `devices.py` and `benchmark.py` (model sizing from the file, GPUs, the speed test, ADR-0033) |
| | `storage/` | `audit.py` (`AuditLog`), `memory/` (`facts.py`, `profile.py`, `defaults.py`, `episodes.py`, `skill_stats.py`, `suggestions.py`, `undo.py`, `schema.py`, ADR-0036, ADR-0044, ADR-0046–0048), `chats.py` (`ChatStore`: past chats and their recall index, ADR-0034), `secrets.py` (`SecretStore`: MCP keys and sign-ins, encrypted, ADR-0031), `skills.py` (`SkillStore`: the user's skills, ADR-0032), `skill_drafts.py` (`SkillDraftStore`: quarantined `skills/_drafts/` and `skills/_history/`, ADR-0048) |
| foundation | `config/`, `shared/` | `config/`: `settings.py`, `models.py`, `mcp.py`, `companion.py`, `store.py` (`config.json`). `shared/`: pure leaf utilities with no upward imports (`paths.py`, `urls.py` including `redact`, `text.py` tag shielding & clipping, `clock.py`, `page_signals.py`, `intents.py`). |

### A request, end to end

1. The companion sends `instruction.submit`, with any images and file paths the user attached
   (ADR-0049). `api/server.py` authenticates the connection and calls the handler in
   `api/handlers.py`, which calls `Agent.submit`; `agent/attachments.py` checks the attachments
   before anything starts.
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
| `src/core/` | `transport.ts` (WebSocket + JSON-RPC), `client.svelte.ts` (reactive state projection), `transcript.ts`, `types.ts`, `errors.ts` |
| `src/platform/` | `window.ts`: typed wrappers for the Rust commands |
| `src/features/character/` | sprite, speech bubble (`speech.svelte.ts`), chat badge, menu, gestures, window placement (`windowPlacement.svelte.ts`), sleep (`sleep.svelte.ts`) |
| `src/features/chat/` | chat panel, messages, tool steps, approval card, learning review cards (`LearningCard`), task report with Undo task (`TaskReport`), composer with attachments (`attachments.ts`, ADR-0049), past chats (`ChatHistory`) |
| `src/features/settings/` | settings shell, one component per page, form controls |
| `src/ui/` | shared widgets: `Icon`, `RichText` |
| `src/styles/` | design tokens and base CSS |
| `src-tauri/src/` | `lib.rs` (builds the app), `core_process.rs`, `placement.rs`, `input.rs`, `windows.rs`, `tray.rs`, `attach.rs` (Open dialog and image reads, ADR-0049) |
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
