# Roadmap

Phases are framed as **questions to answer**, not technologies to build with. Each phase ends
with ADRs that unlock the next one. Phases may overlap; dates are added only once committed.
Every item marked *ADR* is a technical commitment that needs a decision record before it is
built. Why this order, and how each idea compares with what exists, is in
[research/positioning.md](research/positioning.md).

## Where SPA stands (2026-12-17)

SPA is a Windows developer preview, version 0.4.0. Phases 0–4 below are done or nearly done:
the agent loop, the companion, computer use, the browser, MCP, skills, memory and approvals all
ship in the preview. Phase 5 is under way (ADR-0045–0056, ADR-0066–0072), and ADR-0057–0065
decide the first parts of Phases 6 and 7. From Phase 5 on, the plan follows SPA's positioning in
[vision.md](vision.md): **Observe, Learn, Act**, built on a harness for small models, a
companion that is the control center, execution the user can check and undo, and intelligence
the user owns.

## Phase 0 — Foundations ✅
- [x] Repository, rules (AGENTS.md), decision process (ADRs), experiment template.
- [x] License: Apache-2.0 ([ADR-0002](decisions/0002-license-apache-2.md)).
- [x] Hardware tiers ([ADR-0003](decisions/0003-target-hardware-tiers.md)) and OS order
      Windows → macOS → Linux ([ADR-0005](decisions/0005-os-targets.md)).
- [ ] Survey of existing small models, runtimes, computer-use approaches, MCP clients and
      overlay techniques. Partly covered by the experiments and
      [research/positioning.md](research/positioning.md).

## Phase 1 — Measure before building ✅
- [x] Evaluation harness with blocking safety gates
      ([ADR-0015](decisions/0015-evaluation-framework.md), [eval/](../eval/)): tool calling,
      injection gates, multi-turn episodes, long tasks, computer use, a real MCP server,
      resource numbers in every report.
- [x] Shortlist and final comparison of candidate models on T2 hardware, including CPU-only
      runs ([experiments/](../experiments/)).
- [ ] BFCL, and repeat T1 runs on a real T1 machine.
- [ ] Final base model (open question Q-002).

## Phase 2 — Minimal agent loop ✅
- [x] Code-driven loop: instruction → plan → tool call → observe → verify → report
      ([ADR-0016](decisions/0016-agent-loop-architecture.md)).
- [x] One permission policy, approval cards, audit log, stop key; Manual and Auto modes
      ([ADR-0012](decisions/0012-permission-approval-policy.md),
      [ADR-0027](decisions/0027-approval-modes.md), [ADR-0041](decisions/0041-fewer-approvals.md)).
- [x] MCP servers, local and remote, with keys in an encrypted store
      ([ADR-0031](decisions/0031-remote-mcp-servers-and-secrets.md)); skills
      ([ADR-0032](decisions/0032-skills.md)).
- [x] Memory: About you, saved facts, default apps, long-chat summaries and recall
      ([ADR-0034](decisions/0034-long-chat-recall.md), [ADR-0036](decisions/0036-about-you-and-saved-facts.md),
      [ADR-0044](decisions/0044-default-apps.md)); long tasks folded step by step
      ([ADR-0037](decisions/0037-long-tasks-and-big-input.md)).
- [x] Optional cloud models, off by default and always labelled
      ([ADR-0043](decisions/0043-cloud-model-providers.md)).

## Phase 3 — Companion prototype ✅
- [x] An original pixel-art character driven only by real agent events, with chat, approvals,
      sleep and a bed ([ADR-0021](decisions/0021-character-design-direction.md),
      [ADR-0023](decisions/0023-companion-sprite-size.md)).
- [x] Full customisation of the character and its bed, size and opacity.
- [x] One Windows installer with the runtime inside; models downloaded only after the user
      agrees; previews published on Releases ([ADR-0020](decisions/0020-packaging-distribution.md)).

## Phase 4 — Computer use ✅ (hardening continues)
- [x] App windows through the accessibility tree, grounded actions that report what changed,
      vision only as a fallback ([ADR-0017](decisions/0017-computer-use-perception.md),
      [ADR-0035](decisions/0035-grounded-computer-use.md),
      [ADR-0038](decisions/0038-harder-computer-use.md)).
- [x] Browser use in SPA's own browser profile
      ([ADR-0040](decisions/0040-browser-use.md), [ADR-0042](decisions/0042-browser-choice-and-sign-in.md)).
- [ ] The full Windows computer-use suite on real apps, with pass rates per hardware tier.

## Phase 5 — Dependable small-model work *(next)*
*Can a 2B–9B model complete everyday tasks as reliably as a large one, and can the user always
check and undo what it did?*
- [x] **Constrained decoding, measured first:** llama.cpp already holds Qwen3.5's tool calls to
      the offered tools and argument names, and in 451 calls on the eval suites neither working
      model sent a call that broke its schema. Forcing a schema turned wrong values into valid
      but different ones, so SPA keeps checking every call and reporting errors to the model,
      and never forces values ([experiment](../experiments/2026-12-06-tool-call-constraints/README.md)).
- [x] **Reflexes for proven skills:** a skill that worked the same way several times can run as
      code, off until the user turns it on, plus a few exact slash commands
      ([ADR-0061](decisions/0061-approved-local-routines-and-reflex.md)).
- [ ] **Instant commands:** simple, unambiguous requests (scroll, switch tab, open an app)
      handled by deterministic code before the model is called, through the same permission
      policy (*ADR*).
- [ ] **Steering mid-task:** a correction typed or said while SPA works reaches the running task
      between two steps, without starting over (*ADR*).
- [x] **Undoable file work:** deletes go to the Recycle Bin; moves, renames and new files are
      recorded so "undo this task" restores them, with a task report written by code
      ([ADR-0045](decisions/0045-undo-and-task-report.md)).
- [x] **Checks after each step**, so the code, not the model, decides whether a step worked,
      with failures classified and past fixes recalled
      ([ADR-0046](decisions/0046-step-verification-and-error-recovery.md)); an outcome check by
      the loaded model at the end ([ADR-0054](decisions/0054-routing-and-outcome-check.md)).
- [x] **Escalation:** a step the small model keeps failing first thinks harder, chosen by code
      from real failures and measured per model ([ADR-0056](decisions/0056-adaptive-effort.md);
      no model has been measured yet, so Auto does not think harder today), and can then step up
      to a stronger local model
      ([ADR-0058](decisions/0058-model-standby-and-inference-arbiter.md)).
- [x] **Planted copies:** after outside text, a copy the user did not ask for asks first
      ([ADR-0057](decisions/0057-unrequested-copy-and-initiator.md)).
- [ ] Eval suites that measure all of the above, as blocking gates where they guard safety.

## Phase 6 — The companion as the control center
*Can the character be the fastest way to use SPA, not just its face?*
- [ ] **A panel on the character:** the running task and its steps, pending approvals, the
      active model, memory and CPU/GPU use, and what can be undone
      ([ADR-0059](decisions/0059-control-center-summon-and-presence.md)).
- [ ] **Drop onto the character:** files, folders or text dropped on it become a task (organise
      this folder, summarise this PDF).
- [x] **Summon hotkey:** brings the character next to the cursor, with the selected text when
      the user turned that on ([ADR-0059](decisions/0059-control-center-summon-and-presence.md)).
- [ ] **Zero-setup:** the welcome picks the model that fits the PC and sets it up after one
      confirmation.
- [ ] **Voice:** local speech in and out, push-to-talk first, with the microphone closed
      otherwise (*ADR*).
- [ ] **Show me how:** SPA's own pointer highlights what to click while the user does the
      clicking, and a rehearsal plays a task without touching anything; every action is refused
      by the permission policy while either is on (*ADR*, builds on
      [ADR-0071](decisions/0071-spas-own-pointer.md)).
- [ ] Signed installers and a user-controlled updater (ADR-0020, still open).

## Phase 7 — Awareness, by permission
*Can SPA help with what the user is doing right now, without screenshots in the background and
without draining the battery?*
- [ ] **Opt-in context:** the active app and window title, the selection and the clipboard,
      read only while the user allows it; accessibility tree first, vision only on demand;
      sensitive apps excluded by default; nothing stored unless the user asks (*ADR*).
- [ ] **Proactivity levels:** Off (default) → Notice (understands, stays quiet) → Suggest →
      Act on routines the user approved; deterministic watches, an inbox, quiet hours and a
      firewall for what watch runs may do
      ([ADR-0060](decisions/0060-proactive-watches-and-inbox.md),
      [ADR-0061](decisions/0061-approved-local-routines-and-reflex.md)).
- [ ] **Automations follow-up:** guided editing, approval in chat, reminder delivery and the
      local task pilot are in the developer preview. Qualify production read connectors and
      verify invitations, wake cost and mixed-DPI placement on supported machines
      ([ADR-0065](decisions/0065-automation-authoring-and-scheduled-tasks.md),
      [implementation plan](plans/2026-12-12-automations.md)).
- [ ] **Resource manager:** unload the model when idle and reload on demand, with an idle memory
      budget under 200 MB and one priority arbiter for the model
      ([ADR-0058](decisions/0058-model-standby-and-inference-arbiter.md)); gaming and battery
      next.

## Phase 8 — Learning from the user
*Can SPA learn a task from being shown once, and get better without retraining?*
- [ ] **Teach Mode:** the user demonstrates a task; SPA drafts a skill with its steps and
      variables, dry-runs it, and saves it only when the user approves, so ADR-0032's rule
      (only the user adds skills) still holds (*ADR*).
- [ ] **Save a successful task as a skill**, offered after it works.
- [ ] **Personal timeline:** an opt-in, text-only history of permitted activity, organised by
      project and searchable ("the article I read about local inference last week"), with
      exclusions and one-click delete; never screenshots (ADR-0017) (*ADR*).
- [ ] **Specialised adapters:** LoRA SFT and DPO on SPA's own tool schema and computer-use
      actions ([ADR-0019](decisions/0019-training-methodology.md)), hot-swappable, trained on
      consented, cleaned traces only; settles Q-002.

## Phase 9 — Ecosystem
*Can SPA reach more people and work alongside other tools without giving up privacy?*
- [x] **MCP Marketplace:** a curated offline catalogue plus opt-in search of the official registry
      ([ADR-0068](decisions/0068-mcp-marketplace.md)).
- [ ] **Easier MCP connections:** sign-in with the user's own client ID and secret, testing a
      server before it is saved, importing an `mcpServers` snippet, and logs and Restart for local
      servers (*ADR*, amends [ADR-0031](decisions/0031-remote-mcp-servers-and-secrets.md) and
      ADR-0068).
- [ ] **macOS, then Linux** ([ADR-0005](decisions/0005-os-targets.md)).
- [ ] **Portable profile:** export and import memory, skills, settings and character as one
      encrypted file; it survives a model change or a new PC (*ADR*).
- [ ] **Working with other agents:** hand a task to an agent the user connected, through MCP,
      and let other tools use SPA as an MCP server, all under SPA's one permission policy (*ADR*).
- [ ] **Sharing skills:** a simple way to publish and install skills, still installed only by
      the user (*ADR*).

## Targets to measure

Engineering goals, not results yet. Each is measured per hardware tier and reported by the
eval harness, and SPA is compared with other open-source agents on the same hardware, model,
tasks and permissions.

| Measure | Target |
|---|---|
| Idle memory of SPA itself, without a loaded model | under 200 MB |
| Simple deterministic command, end to end | under 0.5 s |
| Routine tasks completed fully on the device | over 80% |
| Learned skills that succeed on a fixed test suite | over 95% |
| Tasks whose result the code verified | over 95% on tested workflows |
| Data sent off the device in offline mode without approval | zero |
| Idle CPU and battery impact | minimal, measured per machine |

## Not planned

- Sign-ins with subscriptions whose terms forbid third-party apps (ADR-0043).
- Recording the screen continuously, or keeping screenshots (ADR-0017).
- Telemetry or any data leaving the device without the user turning it on (AGENTS.md §3).
