# Positioning: where SPA can stand out

- **Date:** 2026-12-06
- **Question:** Personal AI agents with memory, computer use, proactivity and even animated
  characters are no longer rare. What should SPA be best at, and which ideas are worth building
  next?
- **Sources:** two outside strategy reviews written for the maintainer by general-purpose AI
  assistants (2026-12-06), checked against SPA's code and decision records on the same day.
  The reviews' claims about other products were **not verified by us**. Treat the product names
  below as leads to study, not as facts.
- **Summary:** SPA should not try to be a smaller copy of a cloud assistant. Its strongest
  ground is the combination nobody owns yet: **a small model made dependable by its harness,
  a companion that is the visible control center of the agent, and execution the user can
  check and undo, all on the user's own computer.** Most "table stakes" (MCP, tools, memory,
  skills, computer use, approvals) are already built. The next work is reliability, then the
  character as an interface, then opt-in awareness, then learning from the user.

## The landscape, as the reviews describe it

The reviews group other personal agents into three kinds:

| Kind | What they lead on | Where SPA can differ |
|---|---|---|
| Cloud personal agents from the large AI labs | Strong models, proactivity, memory, cloud computers | Works offline, no provider lock-in, the user's data stays home |
| Autonomous task platforms | Long multi-step jobs, parallel agents, artifacts | Light, continuous help on the user's own desktop |
| Self-hosted, open-source agent frameworks | Model choice, integrations, self-improving skills | Zero-setup for non-developers, a harness built for small models, a desktop companion |

The open-source projects the reviews call closest to SPA, to study next: OpenClaw (self-hosted,
model-independent agent), Hermes Agent (skills it writes itself, memory), OpenJarvis (a research
framework for efficient on-device agents), Screenpipe (local screen and audio memory),
Microsoft's Record-and-Run and Skill Recorder (learning from demonstrations) and Deka (desktop
context plus demonstrations). One review cites a result from the OpenJarvis work: swapping a
frontier model for a small one inside an agent stack built for frontier models cost 25–39
points of accuracy. If that holds, it supports SPA's core bet that the harness, not the model
alone, decides how well a small model does.

## The two reviews, compared

They agree on most points. Where they differ, the second review argued for less scope.

- **Agreed:** a harness built for small models is the strongest moat; the companion should be a
  working interface, not a mascot; checked and reversible execution turns small models' biggest
  weakness into a reason to trust SPA; MCP, tool calling and chat memory are now table stakes,
  not selling points.
- **Scope:** the second review warns that continuous screen recording, learning from
  demonstrations, cross-device sync and fine-tuning all at once would stall a small team. Pick
  one signature workflow that proves "small model + companion" first.
- **Battery:** "ambient" awareness must not take screenshots and run a vision model in the
  background. Use the accessibility tree, the active window and the clipboard, and start vision
  only when the user asks or a cheap check finds a clear reason. This matches ADR-0017 and
  ADR-0030 already.
- **Subscriptions:** the second review warns that driving a consumer chat subscription through a
  scraped web session breaks the provider's terms. SPA does not do that. ADR-0043 uses the
  provider's own "Sign in with ChatGPT" OAuth flow, which its terms allow, and rejects Claude
  and Google subscription sign-ins because their terms forbid them. Recheck the terms before
  each release that ships the feature.

## Each idea against what SPA has today

| Idea | Status in SPA (2026-12-06) | What is left |
|---|---|---|
| A harness built for small models | **Partly built.** Code-driven loop with budgets (ADR-0016), schema-checked calls (ADR-0011), a small core tool set with the rest loaded on demand (ADR-0029), long tasks folded step by step (ADR-0037), tool calls that already match their schema without forcing ([experiment](../../experiments/2026-12-06-tool-call-constraints/README.md)), an eval harness with blocking safety gates (ADR-0015). | A "reflex" path that handles simple commands without the model; routing hard steps to a bigger local or cloud model; LoRA adapters for SPA's own tool schema (ADR-0019). |
| Zero-setup local AI | **Mostly built.** One installer with the runtime inside; SPA measures the PC, recommends the model that fits, downloads it after the user agrees, and offers a speed test (ADR-0020, ADR-0033). | Pick and set up the best fit automatically in the welcome, with one confirmation; signed installers and an updater (ADR-0020, open). |
| The companion as a working interface | **Partly built.** Animations come only from real events; it waits for approvals, sleeps, reacts to clicks and drags, and is fully customisable (ADR-0021, ADR-0023). | A panel on the character with the running task, its steps, permissions, model and memory use; drop files, folders or text onto it; a hotkey that brings it to the cursor with the selected text; voice. |
| Checked and reversible execution | **Partly built.** Every tool call passes one policy and lands in the audit log (ADR-0012); approval cards; computer-use actions report what changed (ADR-0035); memory changes have Undo (ADR-0036). | Deletes go to the Recycle Bin; file moves and renames recorded so "undo this task" works; checks before and after each step; a short report at the end of a task. |
| Awareness of what the user is doing | **Not built.** SPA reads a window or the clipboard only when a task needs it. | Opt-in context: the active app and window, the selection and the clipboard; accessibility tree first, vision only on demand; sensitive apps excluded; nothing stored by default. |
| Proactivity with levels | **Not built.** The Manual and Auto modes (ADR-0027, ADR-0041) decide what needs approval, not when SPA may speak up. | Levels from Off (the default) through Suggest to Act on routines the user approved, and learning when to stay quiet. |
| Resource awareness | **Partly built.** Hardware tiers (ADR-0003), model memory sized from the GGUF file, CPU and Vulkan runtimes, speed test (ADR-0033), resource numbers in every eval report. | Unload the model when idle, gaming or on battery; an idle memory budget; measured targets per hardware tier. |
| Learning by watching (Teach Mode) | **Not built.** Skills exist in the open Agent Skills format, and only the user adds or changes them (ADR-0032). | Record a demonstration, draft a skill from it, dry-run it, and save it only when the user approves, which keeps ADR-0032's rule. Also offer to save a successful task as a skill. |
| A personal timeline | **Partly built.** Local SQLite memory, the About you profile, saved facts and recall of earlier chats (ADR-0018, ADR-0034, ADR-0036). | An opt-in, text-only activity timeline (no screenshots, per ADR-0017) organised by project, searchable, with exclusions and one-click delete. |
| Working with other agents | **Partly built.** MCP servers, local or remote (ADR-0031); optional cloud models (ADR-0043). | Hand a task to another agent the user connected, through MCP; let other tools use SPA as an MCP server; one permission system for all of it. |
| A portable personal profile | **Partly built.** Everything is local and the user can see, edit and clear it. | Export and import of profile, memory, skills and settings as one encrypted file. |
| Generic MCP, tool calling and chat memory | **Built.** | Keep them solid; they are table stakes, not the pitch. |

## What this means for the plan

The [roadmap](../roadmap.md) turns this into phases. The order follows the second review's
advice to prove one thing first: make small-model work dependable and undoable, then make the
companion the way people use SPA, then add opt-in awareness, then learning. Each new technical
commitment still needs its own ADR before it is built.
