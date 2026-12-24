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
| **SPA Reflex & Skill Compiler** | Deterministic step verification, error recovery, selective post-task reflection, and quarantined Markdown skill drafting/patching (ADR-0046–0048), approved local routines and reflexes (ADR-0061, ADR-0064) | `agent/verifier.py`, `agent/recovery.py`, `agent/learning/`, `agent/reflex.py`, `services/reflex_service.py`, `storage/skill_drafts.py` |
| **SPA Effort** | Code-made, per-step thinking: a ladder raised by real failures and lowered by verified steps, gated per model and surface (ADR-0056) | `agent/effort.py`, `runtime/profiles.py` (`effort_of`), `spa_model` (`GenerationConfig.thinking`) |
| **SPA Lifecycle** | Model standby when idle and one priority arbiter for the model: P0 the user, P1 proactive, P2 learning (ADR-0058) | `runtime/lifecycle.py`, `runtime/resources.py` |
| **SPA Watches** | Deterministic tier-1 checks, the Proactive Inbox, the `limit_watch_runs` firewall and the Ask later queue (ADR-0060, ADR-0064) | `services/watch_service.py`, `services/routine_service.py`, `agent/proactive.py`, `storage/watches.py`, `policy/rules.py` |

## Core: `packages/spa-core/src/spa_core/`

Layers from top to bottom. A module imports only from its own layer or the layers below.

| Layer | Package | What lives there |
|---|---|---|
| entry | `cli.py`, `__main__.py` | `spa-core` command: parses arguments, runs `Application` |
| composition root | `app.py` | `Application`: builds every service once and wires them together |
| transport | `api/` | `server.py` WebSocket transport, `handlers.py` facade, `routers/` domain RPC routers (`agent_rpc`, `settings_rpc`, `memory_rpc`, `model_rpc`, `capabilities_rpc`, `learning_rpc`, `watch_rpc`, `resource_rpc`, `web_profile_rpc`), `connection.py` |
| application services | `services/` | `model_service.py` (local/cloud switching, catalog, vision), `setup_service.py` (downloads & speed tests), `mcp_service.py` (MCP lifecycle, marketplace connect/cancel, secrets, OAuth, cua-driver), `skill_service.py`, `browser_service.py`, `learning_service.py` (draft/suggestion approvals, episodes, skill rollback), `reflex_service.py` (the fast path: SPA's own commands and enabled reflexes, run without the model), `routine_service.py` (approving proposed watches and saving routines, with their rehearsals), `watch_service.py` + `sensors/` (`fs_sensor`, `http_sensor`, `schedule_sensor`, `mcp_sensor`, `spa_sensor`, `gate`, ADR-0060) |
| behaviour | `agent/` | `controller.py` (lifecycle & loop), `turn.py` (`TurnState`, what the steps of one task share, and what each step says comes next, ADR-0075), `ending.py` (`close_task`, the one end of every task, ADR-0075), `bounded.py` (a model call that Stop and the time limit can end, ADR-0075), `state.py` (`SessionState`, `TaskRun`, `StepTrace`), `guards.py` (`LoopGuard`), `step_executor.py` (`StepExecutor`), `verifier.py` (post-step checks, ADR-0046), `recovery.py` (error classification & past-fix advisor, ADR-0046), `learning/` (`trace.py`, `gate.py`, `reflector.py`, `distiller.py`, `coordinator.py`, ADR-0047–0048), `context_pipeline.py` (`ContextPipeline`), `approvals.py`, `context.py` (context budget & folding, ADR-0037), `pieces.py` (`read_more`, ADR-0037), `attachments.py` (images, files and a Summon selection attached to a message, ADR-0049, ADR-0059), `effort.py` (`EffortLadder`, ADR-0056), `proactive.py` (warm-only digest, Discuss, rehearsal & bounded Act, ADR-0060–0061), `reflex.py` (0-token slash commands & compiled skill reflexes, ADR-0061), `compaction.py`, `recall.py` (ADR-0034), `tool_finder.py` (`find_tools`, ADR-0029), `skills.py` (ADR-0032), `skill_match.py` (code picks the skill a message is about, ADR-0079), `prompt.py`, `events.py`, `chats.py`, `report.py` and `undo.py` (ADR-0045) |
| capabilities | `tools/` | `base.py` (`Tool`, risks, schema helpers), `registry.py`, `changes.py` (file changes through the Recycle Bin, recorded for Undo task, ADR-0045), `builtin/` (one module per tool family; `browser/` subpackage drives SPA's browser, ADR-0040, and fills in the user's saved details, ADR-0077) |
| | `integrations/` | `mcp.py`, `mcp_oauth.py`, `mcp_catalog.py`, `mcp_catalog.json` (ADR-0031, ADR-0068); `cua/` (`driver.py`, `scene.py`, `filling.py`, `diffing.py`, `predicates.py`, `schema.py`, `constants.py`, `own_browser.py`, `popups.py` reads a window that shows nothing, `window_keys.py` sends keys to a window with no text field, ADR-0076), `cua_tools.py`, `cua_grounding.py` (computer use through cua-driver, ADR-0026, ADR-0029, ADR-0035, ADR-0039, ADR-0069; tells the companion where it acts, ADR-0071); `private_windows.py`; `recycle_bin.py` (ADR-0045); `win32_ui.py` (ADR-0038); `win32_uia.py` (finds, focuses and scrolls to a control, and tells where a web dialog ends, ADR-0069); `win32_system.py` (battery & fullscreen focus probes for watches, ADR-0060); `browser/` (`session.py`, `reader.py`, `installed.py`, `cookies.py`, ADR-0040, ADR-0042, ADR-0050; `veil.py` and `pictures.py` keep the user's saved details from the model, ADR-0077) |
| | `policy/` | `types.py` (`Decision`, `PolicyContext` with the task's `initiator`, `PolicyRule`), `rules.py` (ordered `RULES`, including `limit_watch_runs` and `ask_unrequested_copy`, ADR-0057, ADR-0060), `engine.py` (`decide`, and `prepare_checked`, which refuses a path before a tool opens it), `paths.py` (off-limits, key and startup files), `grants.py`, `private_text.py` (the user's own data in a call, ADR-0041, and the files and folders the user named, ADR-0073), `danger.py` (re-exports page signals from `shared/`) |
| infrastructure | `runtime/` | `llama.py` (`LlamaServer`), `cloud.py` and `chatgpt_auth.py` (cloud models the user chose: OpenRouter and the ChatGPT plan, ADR-0043), `hardware.py` (probes), `profiles.py` (the model catalog, where each model runs here, vision projectors and their memory cost, measured effort profiles, ADR-0056), `lifecycle.py` (`ModelLifecycle`, `InferenceArbiter`, ADR-0058), `resources.py` (memory and VRAM in use), `downloads.py` (checked downloads the user asked for, ADR-0030), `gguf.py`, `sizing.py`, `devices.py` and `benchmark.py` (model sizing from the file, the limit for old prompts, GPUs, the speed test, ADR-0033, ADR-0074) |
| | `storage/` | `audit.py` (`AuditLog`), `web_profile.py` (`WebProfileStore`: the details SPA fills into websites, encrypted in a file of their own, ADR-0077), `memory/` (`facts.py`, `profile.py`, `defaults.py`, `episodes.py`, `skill_stats.py`, `suggestions.py`, `undo.py`, `schema.py`, ADR-0036, ADR-0044, ADR-0046–0048), `chats.py` (`ChatStore`: past chats and their recall index, ADR-0034), `secrets.py` (`SecretStore`: MCP keys and sign-ins, encrypted, ADR-0031), `skills.py` (`SkillStore`: the user's skills, ADR-0032), `skill_drafts.py` (`SkillDraftStore`: quarantined `skills/_drafts/` and `skills/_history/`, ADR-0048), `watches.py` (`watches.db`: watches, their progress and the Proactive Inbox, ADR-0060) |
| foundation | `config/`, `shared/` | `config/`: `settings.py`, `models.py`, `mcp.py`, `companion.py`, `store.py` (`config.json`). `shared/`: pure leaf utilities with no upward imports (`paths.py`, `urls.py` including `redact`, `text.py` tag shielding & clipping, `clock.py`, `page_signals.py`, `intents.py`, `secret_paths.py`, `labels.py` and `countries.py` for comparing a form's labels and country names, ADR-0077). |

### A request, end to end

1. The companion sends `instruction.submit`, with any images, file paths or Summon selection the
   user attached (ADR-0049, ADR-0059). `api/server.py` authenticates the connection and calls the handler in
   `api/handlers.py`, which calls `Agent.submit`; `agent/attachments.py` checks the attachments
   before anything starts.
2. `agent/controller.py` starts a task thread:
   - It builds the system prompt (`agent/prompt.py`).
   - It fits the request into the context window (`agent/context.py`), folding older steps of a long task and keeping big input aside (`agent/pieces.py`).
   - It asks the effort ladder (`agent/effort.py`) whether this reply should think, from what the last step showed (ADR-0056).
   - It asks the model (`spa_model` backend served by `runtime/llama.py`, or the cloud model the user chose through `runtime/cloud.py`).
3. For each tool call the model proposes, the controller:
   - checks the arguments against the tool's schema;
   - asks `policy.decide` whether to allow, ask or deny;
   - when the answer is "ask", opens an approval card (`agent/approvals.py`) and waits for
     the user;
   - runs the tool and writes every step to the audit log (`storage/audit.py`). The log keeps
     what was decided, sizes and short hashes, not the text of files, pages or command output, and
     `storage/redact.py` masks key shapes in it, in chats and in saved lessons (ADR-0073). It
     rotates at 5 MB over four files, drops entries older than the `log_days` setting and can
     be cleared by the user (`audit.clear`). What an earlier version saved is masked once, in
     the background after the first start; Undo records are left as they are.
4. Every step is emitted as an event (`tool.started`, `approval.requested`,
   `task.completed`, …). The companion turns these events into what the character does.
   Right before a step that can change something runs, its tool and masked target are noted in
   `chats.db`, and how it went right after (ADR-0075).
5. Every task ends in `close_task` (`agent/ending.py`): an answer, a question, a limit, Stop, a
   model that failed or an error. It saves the user's message, the results so far and a closing
   note written by code that says what was done and what may have happened. The last event carries
   `end` with the kind and a plain reason. A task that SPA itself did not survive is reported at
   the next start from the noted steps; nothing runs again by itself.
6. On the way out, `agent/chats.py` stores the events the chat shows with the open chat
   (`storage/chats.py`, which also indexes their text for recall), and the agent's clipped
   history after each task. In a summarized chat, `agent/recall.py` searches that index for the
   parts the model only has a summary of (wired to the open chat in `app.py`). The companion builds
   its transcript with one reducer (`core/transcript.ts`) for live events and for a reopened
   chat's stored events alike.

## Companion: `companion/`

| Folder | What lives there |
|---|---|
| `src/main.ts` | Mounts the companion window, or the settings window for `#settings` |
| `src/windows/` | `CompanionWindow.svelte`, `SettingsWindow.svelte`: composition only; `PointerWindow.svelte` draws SPA's pointer (ADR-0071) |
| `src/core/` | `transport.ts` (WebSocket + JSON-RPC), `client.svelte.ts` (reactive state projection), `transcript.ts`, `presence.ts` (the one reducer from core events to the character's state, ADR-0059), `types.ts`, `errors.ts` |
| `src/platform/` | `window.ts`: typed wrappers for the Rust commands |
| `src/features/character/` | sprite, speech bubble (`speech.svelte.ts`), proactive notice bubble (`NoticeBubble.svelte`), chat badge, menu, gestures, window placement (`windowPlacement.svelte.ts`), sleep (`sleep.svelte.ts`) |
| `src/features/hud/` | compact Control Center HUD (`ControlHud`, `ResourceStrip`, `SelectionChip`, `TaskStepsCard`, `UndoDrawer`, ADR-0059) |
| `src/features/inbox/` | Proactive Inbox (`ProactiveInbox`, `WatchProposalCard`, ADR-0060–0061) |
| `src/features/chat/` | chat panel, messages, tool steps, approval card, learning review cards (`LearningCard`), task report with Undo task (`TaskReport`), composer with attachments (`attachments.ts`, ADR-0049), past chats (`ChatHistory`) |
| `src/features/settings/` | consolidated 8-section settings shell with quick-jump search, `WatchesPage`, `EgressPage`, `EffortPanel`, `AgentProfilePanel` (ADR-0077), form controls; `mcp/` (marketplace, your own app and service accounts, ADR-0068, ADR-0078); `pages/skills/` (checking and trusting a skill, its editor and drafts, ADR-0079) |
| `src/ui/` | shared widgets: `Icon`, `RichText` |
| `src/styles/` | design tokens and base CSS |
| `src-tauri/src/` | `lib.rs` (builds the app), `core_process.rs`, `placement.rs`, `input.rs`, `windows.rs`, `tray.rs`, `attach.rs` (Open dialog and image reads, ADR-0049), `summon.rs` (the Summon hotkey's opt-in selection read through UI Automation, ADR-0059), `pointer.rs` (SPA's own pointer window: never focused, click-through, left out of captures, ADR-0071) |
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
