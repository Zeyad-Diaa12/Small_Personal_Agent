# Decision records (ADRs)

Every significant technical or design decision is recorded here as an
**Architecture Decision Record**. See [ADR-0001](0001-record-architecture-decisions.md).

## Process

1. Pick the next number. Copy [0000-template.md](0000-template.md) to `NNNN-short-title.md`.
2. Fill in context, options, and a recommendation. Status: `Proposed`.
3. Link supporting experiments (`experiments/...`) and research (`docs/research/...`).
4. After review, set status to `Accepted` (or `Rejected`), add it to
   [What is decided](#what-is-decided) and the [index](#index), and update
   [open-questions.md](open-questions.md).
5. ADRs are never deleted or rewritten after acceptance. To change a decision, write a new ADR
   that **supersedes** the old one and mark the old one `Superseded by ADR-XXXX`.

## What is decided

One entry per decision, by topic. The ADR has the reasons and the details, and the [index](#index) has its status.

### Project, code and releases

- [ADR-0001](0001-record-architecture-decisions.md): every significant technical or design decision is recorded as an ADR.
- [ADR-0002](0002-license-apache-2.md): the license is Apache-2.0. Dependencies must be compatible, and commits are signed off with `git commit -s`.
- [ADR-0005](0005-os-targets.md): the OS order is Windows → macOS → Linux.
- [ADR-0006](0006-languages-and-python-tooling.md): Python ≥3.12 with uv, ruff and pytest for core, training and eval, with the companion as a separate process.
- [ADR-0008](0008-monorepo.md): a single repository with planned areas `packages/`, `training/`, `eval/` and `companion/`, each created only when real code arrives.
- [ADR-0009](0009-artifact-storage.md): weights and datasets are on the Hugging Face Hub, never in git, with no Git LFS.
- [ADR-0010](0010-ci-type-checking-pre-commit.md): GitHub Actions CI with ruff, pyright and pytest, plus pre-commit hooks, all added with the first package.
- [ADR-0022](0022-eval-harness-dependencies.md): the current dependency list.
- [ADR-0025](0025-code-structure-and-layering.md): layered packages with one composition root, see [architecture.md](../architecture.md).
- [ADR-0020](0020-packaging-distribution.md): one Tauri installer with a Python sidecar, models downloaded after the user confirms, no silent updates.
- [ADR-0052](0052-in-app-updates.md): in-app updates are read from a fixed `update-feed` release on the public repository, signed with an updater key the maintainer holds as a repository secret, checked at most once a day (a switch turns it off) and installed only when the user presses Install and restart.
- [ADR-0080](0080-packaging-folder.md): the release build is in `packaging/windows/`.

### Models, inference and evaluation

- [ADR-0003](0003-target-hardware-tiers.md): hardware tiers T1, T2 and T3.
- [ADR-0004](0004-base-model-selection-process.md): the model selection process.
- [ADR-0007](0007-inference-engine.md): llama.cpp with GGUF for on-device inference and Transformers for training and eval, behind a model interface.
- [ADR-0015](0015-evaluation-framework.md): hybrid evaluation in `eval/`, where safety cases are blocking gates.
- [ADR-0019](0019-training-methodology.md): training with LoRA SFT and DPO on cloud notebooks, where notebooks are thin launchers and teacher and data licenses are checked.
- [ADR-0030](0030-vision.md): vision per model through the model's own projector, downloaded on request, and images are never stored.
- [ADR-0033](0033-hardware-aware-performance.md): CPU and Vulkan llama.cpp runtimes, with model memory sized from the GGUF file and an on-device speed test the user starts.
- [ADR-0043](0043-cloud-model-providers.md): cloud models only when the user turns them on, through OpenRouter (API key) or the ChatGPT plan (Sign in with ChatGPT), always labelled, images off by default, and no Claude or Google subscriptions because their terms forbid it.
- [ADR-0056](0056-adaptive-effort.md): code, not the model, decides per step when the model thinks harder. Real failures raise it, verified steps lower it, it is measured per model and surface, and thinking text is never returned.
- [ADR-0058](0058-model-standby-and-inference-arbiter.md): the local model is unloaded after an idle time with SPA under 200 MB in standby, and one priority arbiter serves it (user, then proactive, then learning).
- [ADR-0074](0074-memory-and-disk-budget.md): a budget for memory and disk. Old prompts are limited by the model's own size and the computer's memory, few checkpoints are kept per prompt, an upgrade clears the version before it, an uninstall removes every file SPA writes, and the user can delete a model that is not in use.

### The agent loop and long chats

- [ADR-0016](0016-agent-loop-architecture.md): a code-driven agent controller with bounded model decisions and hard budgets, no agent frameworks.
- [ADR-0028](0028-chat-compaction.md): long chats are summarized by the local model past a point the user can adjust.
- [ADR-0034](0034-long-chat-recall.md): rolling chat summaries, plus on-device recall of summarized messages through SQLite full-text search.
- [ADR-0037](0037-long-tasks-and-big-input.md): long running tasks are folded step by step, big input is read in pieces with `read_more`, and there is a context meter.
- [ADR-0046](0046-step-verification-and-error-recovery.md): deterministic per-step verification, structured error classification, and past-fix recall in `memory.db`.
- [ADR-0053](0053-fewer-limits-on-the-model.md): fewer limits on the model. SPA looks before it asks, creates new files in allowed folders with Undo, asks before a clipboard use nobody requested and lets watching tools repeat.
- [ADR-0054](0054-routing-and-outcome-check.md): the loaded local model itself decides the route and whether a task worked, with one automatic retry only where nothing can happen twice.
- [ADR-0070](0070-verified-actions-and-practice.md): task evidence, short-lived visual grounding and isolated practice environments.
- [ADR-0072](0072-resilient-recovery-anchored-context-and-verified-gates.md): anchored structured compaction, task working ledgers, evidence-based finish hooks, tool circuit breakers, cross-step schema learning, strategy escalation, approval bound to the exact action by a digest, and incident-to-eval and consequence-coverage gates.
- [ADR-0075](0075-one-end-for-every-task.md): one end for every task that keeps its work, every action is noted before it runs, failures carry their kind, and code repairs only where nothing can happen twice.

### Tools, approvals and safety

- [ADR-0011](0011-tool-description-format.md): tools are described as MCP definitions plus an `spa` block with risk and companion state, and every call is schema-validated.
- [ADR-0012](0012-permission-approval-policy.md): every tool call goes through one permission policy check with per-risk defaults, an audit log and a kill switch.
- [ADR-0027](0027-approval-modes.md): Manual and Auto approval modes, where Auto still asks for code execution and payments.
- [ADR-0029](0029-deferred-tools.md): every cua-driver tool is offered but only a core set is sent each step, and the rest are loaded through `find_tools`.
- [ADR-0041](0041-fewer-approvals.md): Auto mode asks only for payments, deleting and running code, and after outside text asks to send only when the user's own data could go with it, once per site or app per task.
- [ADR-0045](0045-undo-and-task-report.md): deleted and overwritten files go to the Recycle Bin, every file change is recorded so the user can undo a whole task while its chat exists, and the task report is written by code, not the model.
- [ADR-0051](0051-per-tool-approval-overrides.md): per-tool approval overrides (`Default`, `Ask first`, `Never ask`) in Settings for every tool including CUA and high-risk tools, with an explicit warning, while protected paths and prompt-injection taint checks stay enforced.
- [ADR-0055](0055-unseen-addresses.md): sending to an email address or phone number that neither the user nor anything SPA read ever gave is stopped, first to be looked up and then asked about.
- [ADR-0057](0057-unrequested-copy-and-initiator.md): after outside text, a copy or move the user did not name asks once, before per-tool overrides and Auto mode, and every task records who started it (`user`, `summon`, `watch`).
- [ADR-0073](0073-approval-floors-sensitive-files-and-what-spa-keeps.md): approval floors no setting removes (payments, running code, startup files), sensitive files that always ask, reads outside the allowed folders asked once per folder per task, computer use that stays out of SPA's own windows, and an activity log without file or page text, kept 30 days.

### Computer use

- [ADR-0017](0017-computer-use-perception.md): computer use goes API → accessibility tree → vision, and screenshots are never stored.
- [ADR-0026](0026-computer-use-cua-driver.md): computer use through a managed cua-driver MCP server, off by default, with its telemetry and update checks forced off.
- [ADR-0035](0035-grounded-computer-use.md): computer use grounded in what a window shows. Controls are named by label, every action reports what changed, screenshot points work only for a screenshot the model saw, and a real-app suite checks it.
- [ADR-0038](0038-harder-computer-use.md): harder windows are handled by a real click for classic tabs and lists (the user can turn it off), Space for buttons, and a driver restart that describes a blocking dialog.
- [ADR-0039](0039-bundle-cua-driver.md): cua-driver is bundled in the Windows installer, pinned and signature-checked at build time, and still off until the user turns computer use on.
- [ADR-0063](0063-windows-app-catalog.md): a Windows app catalog of Start-menu shortcuts and packaged Shell AppsFolder apps via ctypes COM, a read-only `find_app` search tool, and `launch_app` focusing an open window instead of starting a second copy.
- [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md): one approval lets SPA work in an app for a task while sending, deleting and paying still ask, an `ask_user` tool ends the task with a question, and computer use refuses a label it cannot find and never reports text it could not see go in.
- [ADR-0067](0067-using-the-real-mouse.md): one real click when a background press changed nothing, never repeating what pays, deletes or sends.
- [ADR-0069](0069-windows-as-data-and-filling-forms.md): windows are read as data with control numbers that stay, whole forms are filled in one checked call (`computer__fill`, `browser_fill`) that never presses Enter or a button, web-based apps get real keys or a refusal, and UI Automation only finds, focuses, scrolls and tells where a web dialog ends.
- [ADR-0071](0071-spas-own-pointer.md): SPA's own pixel-art pointer shows where it acts without ever moving the user's mouse. It is never focused, click-through and left out of screenshots, and "Use my mouse" is removed.
- [ADR-0081](0081-seeing-the-whole-desktop.md): SPA sees every display, the windows not in sight and the open tabs of Chrome, Edge and Brave, stays out of their private windows in every language, and shows the user the pictures it looked at, kept in memory only.

### The browser and websites

- [ADR-0040](0040-browser-use.md): browser use through Playwright in SPA's own Edge profile, with a page reader adapted from browser-use and cua-driver for what lies outside the page.
- [ADR-0042](0042-browser-choice-and-sign-in.md): the user chooses SPA's browser from Edge, Chrome and Brave, always with SPA's own profile. There is a plain window for signing in where sites refuse automation, results name the real browser, and one short rule covers browser, app, screenshot or command.
- [ADR-0050](0050-sign-ins-during-a-task.md): sign-ins are left to the user from their first field, with a normal window offered from the task, sign-in secrets hidden in every address SPA shows, and the sites signed in on SPA's profile listed with Sign out.
- [ADR-0076](0076-long-pages-and-forms.md): the page reader looks at up to 2,000 controls and shows the 200 that matter, lists only what a person can see, checks the whole page for card and sign-in fields, and fills forms with an answer per field.
- [ADR-0077](0077-agent-profile-for-websites.md): an encrypted agent profile that code fills into websites after one card per site and task, with values the model never sees.

### Connected services (MCP)

- [ADR-0031](0031-remote-mcp-servers-and-secrets.md): MCP servers on this computer or remote (https only), with keys, headers and OAuth sign-in kept in a DPAPI-encrypted secret store and never in `config.json`.
- [ADR-0068](0068-mcp-marketplace.md): an offline-first curated MCP marketplace of verified remote streamable-HTTP servers, opt-in search of the official MCP Registry, and atomic one-click OAuth or key-based Connect.
- [ADR-0078](0078-your-own-oauth-app-and-service-accounts.md): connected services through the user's own OAuth app or a service account, with the sign-in server fixed at setup, one local return address, and every call to a service sent once.

### Memory, skills and learning

- [ADR-0018](0018-memory-design.md): local SQLite memory, where secrets are never stored and the user has full control.
- [ADR-0032](0032-skills.md): skills in the Agent Skills format that only the user adds or changes, listed at the end of the prompt and loaded with `use_skill`, whose scripts always ask.
- [ADR-0036](0036-about-you-and-saved-facts.md): an About you profile always in the prompt, plus facts SPA saves when asked, shown with Undo and asking first once a chat read outside text, where only the user edits the free-text fields.
- [ADR-0044](0044-default-apps.md): default apps or sites per kind of task, kept in `memory.db`, set in Settings or saved by SPA with Undo when the user agrees.
- [ADR-0047](0047-post-task-reflection-and-memory-evolution.md): selective async post-task reflection behind a 0-token gate, with tailored memory patching (`add`/`update`/`supersede`), cross-chat episodic lesson recall, and a taint firewall that saves untainted fixes and facts with Undo and stages tainted proposals.
- [ADR-0048](0048-skill-drafting-and-patching.md): Markdown-only quarantined skill drafting in `skills/_drafts/`, targeted skill patching with rollback from `skills/_history/`, and per-skill quality stats that only the user can approve.
- [ADR-0079](0079-choosing-and-trusting-skills.md): code picks skills in a note on the message, imported ones count as outside text until the user trusts their exact files, and `allowed-tools` only narrows.

### The companion

- [ADR-0013](0013-agent-event-contract.md): core and companion talk JSON-RPC 2.0 over a localhost WebSocket whose token, origin check and 127.0.0.1-only binding are mandatory.
- [ADR-0014](0014-companion-ui-tauri.md): the companion is built with Tauri (Rust shell and TypeScript/canvas), with bundled assets only.
- [ADR-0021](0021-character-design-direction.md): an original pixel-art companion driven only by real events.
- [ADR-0023](0023-companion-sprite-size.md): drawn at 48×48 and shown at ×2 or ×3.
- [ADR-0024](0024-first-preview-runtime.md): the first preview's runtime is `packages/spa-core` supervising llama-server, `websockets`, files in local app data, and the companion on Tauri 2 and Svelte 5.
- [ADR-0049](0049-chat-attachments.md): images and files can be attached to a chat message. Images are shrunk, reach only a model that can see and are never stored, and files go as their paths.
- [ADR-0059](0059-control-center-summon-and-presence.md): the companion is a control center with a HUD, a Summon hotkey whose selection read is opt-in, text-only and never stored, and one presence reducer driven by real events.
- [ADR-0062](0062-customizable-shortcuts.md): every SPA shortcut can be changed in one `companion.shortcuts` block. The stop key can't be turned off, a new global key is registered before the old one is released, and the stop key is cached so it works at startup.

### Watches and automations

- [ADR-0060](0060-proactive-watches-and-inbox.md): proactive watches are checked by code first, with an inbox, quiet hours and a `limit_watch_runs` firewall no override can open, amended with generic revocable MCP read grants, a `propose_watch` tool, a reminder lane, display minimization and click-only digests.
- [ADR-0061](0061-approved-local-routines-and-reflex.md): approved local routines are rehearsed by a dry run, and proven skills get reflexes.
- [ADR-0064](0064-automations-and-ask-later-queue.md): one Automations UI with structured routines stored separately from Markdown skills, rehearsed same-volume Act file moves that never overwrite, and an Ask later approval queue with frozen arguments.
- [ADR-0065](0065-automation-authoring-and-scheduled-tasks.md): reviewed automation edits, acknowledged notices, scoped local tasks and conversation invitations from approved connected reads.

### Still open

The final base model (Q-002): Qwen3.5 and Gemma 4 are both kept as working models until a fine-tuning pilot decides. See [open-questions.md](open-questions.md).

## Index

| # | Title | Status |
|---|-------|--------|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-license-apache-2.md) | License code and docs under Apache-2.0 | Accepted |
| [0003](0003-target-hardware-tiers.md) | Support several target hardware tiers | Accepted |
| [0004](0004-base-model-selection-process.md) | Base model selection criteria and shortlist | Accepted (process) |
| [0005](0005-os-targets.md) | Operating system targets and order | Accepted |
| [0006](0006-languages-and-python-tooling.md) | Python for core, training and evaluation; companion as a separate process | Accepted |
| [0007](0007-inference-engine.md) | llama.cpp (GGUF) as the primary local inference engine | Accepted (direction) |
| [0008](0008-monorepo.md) | Single repository (monorepo) | Accepted |
| [0009](0009-artifact-storage.md) | Store model weights and datasets on the Hugging Face Hub | Accepted |
| [0010](0010-ci-type-checking-pre-commit.md) | GitHub Actions CI, pyright type checking, pre-commit hooks | Accepted |
| [0011](0011-tool-description-format.md) | MCP-based tool descriptions with SPA extensions | Accepted |
| [0012](0012-permission-approval-policy.md) | Permission and approval policy | Accepted |
| [0013](0013-agent-event-contract.md) | Agent-event contract over a local WebSocket | Accepted |
| [0014](0014-companion-ui-tauri.md) | Tauri for the desktop companion | Accepted |
| [0015](0015-evaluation-framework.md) | Hybrid evaluation framework | Accepted |
| [0016](0016-agent-loop-architecture.md) | Code-driven agent controller with planning and per-step ReAct | Accepted |
| [0017](0017-computer-use-perception.md) | Computer use via an API → accessibility tree → vision ladder | Accepted |
| [0018](0018-memory-design.md) | Local memory design | Accepted |
| [0019](0019-training-methodology.md) | Training methodology and cloud-notebook training | Accepted |
| [0020](0020-packaging-distribution.md) | Packaging and distribution | Accepted |
| [0021](0021-character-design-direction.md) | Companion character design direction | Accepted (§2 superseded by 0023) |
| [0022](0022-eval-harness-dependencies.md) | Dependencies and model connection for the evaluation harness | Accepted |
| [0023](0023-companion-sprite-size.md) | Companion sprite size 48×48 | Accepted |
| [0024](0024-first-preview-runtime.md) | Runtime choices for the first preview (core + companion) | Accepted |
| [0025](0025-code-structure-and-layering.md) | Code structure and layering | Accepted |
| [0026](0026-computer-use-cua-driver.md) | Computer use through cua-driver | Accepted |
| [0027](0027-approval-modes.md) | Manual and Auto approval modes | Accepted |
| [0028](0028-chat-compaction.md) | Summarizing long chats | Accepted |
| [0029](0029-deferred-tools.md) | Large tool sets, loaded on demand | Accepted |
| [0030](0030-vision.md) | Letting the model see screenshots | Accepted |
| [0031](0031-remote-mcp-servers-and-secrets.md) | Remote MCP servers, their keys, and signing in | Accepted (amended by 0068) |
| [0032](0032-skills.md) | Skills the user installs | Accepted |
| [0033](0033-hardware-aware-performance.md) | Hardware-aware model performance | Accepted |
| [0034](0034-long-chat-recall.md) | Rolling summaries and recall for long chats | Accepted |
| [0035](0035-grounded-computer-use.md) | Grounded computer use: labels, action reports, screenshot fallback and a real-app suite | Accepted |
| [0036](0036-about-you-and-saved-facts.md) | About you and saved facts | Accepted |
| [0037](0037-long-tasks-and-big-input.md) | Long tasks, big input and a context meter | Accepted |
| [0038](0038-harder-computer-use.md) | Computer use in harder windows: real clicks for classic tabs and lists, Space for buttons, recovery from dialogs, and a harder suite | Accepted |
| [0039](0039-bundle-cua-driver.md) | Bundle cua-driver in the Windows installer | Accepted |
| [0040](0040-browser-use.md) | Browser use in SPA's own Edge window: Playwright, a page reader adapted from browser-use, cua-driver for dialogs | Accepted |
| [0041](0041-fewer-approvals.md) | Fewer approvals: Auto asks for payments, deleting and the user's data | Accepted |
| [0042](0042-browser-choice-and-sign-in.md) | Choosing SPA's browser (Edge, Chrome or Brave) and signing in to sites | Accepted |
| [0043](0043-cloud-model-providers.md) | Cloud models through OpenRouter and the ChatGPT plan | Accepted |
| [0044](0044-default-apps.md) | Default apps and sites for kinds of tasks | Accepted |
| [0045](0045-undo-and-task-report.md) | Undo a task's file changes, and a report of what changed | Accepted |
| [0046](0046-step-verification-and-error-recovery.md) | Per-step verification and structured error recovery | Accepted |
| [0047](0047-post-task-reflection-and-memory-evolution.md) | Post-task reflection and tailored memory evolution | Accepted |
| [0048](0048-skill-drafting-and-patching.md) | Quarantined skill drafting, targeted patching, and rollback | Accepted |
| [0049](0049-chat-attachments.md) | Attaching images and files to a chat message | Accepted |
| [0050](0050-sign-ins-during-a-task.md) | Sign-ins during a task, secrets in addresses, and signed-in sites | Accepted |
| [0051](0051-per-tool-approval-overrides.md) | Per-tool user approval overrides | Accepted |
| [0052](0052-in-app-updates.md) | In-app updates from the public Releases page | Accepted |
| [0053](0053-fewer-limits-on-the-model.md) | Fewer limits on the model | Accepted |
| [0054](0054-routing-and-outcome-check.md) | Routing and an outcome check by the loaded model | Accepted |
| [0055](0055-unseen-addresses.md) | Ask before sending to an address SPA has not seen | Accepted |
| [0056](0056-adaptive-effort.md) | Adaptive effort: code decides when the model thinks harder | Accepted |
| [0057](0057-unrequested-copy-and-initiator.md) | Ask before an unrequested copy after outside text; who started a task | Accepted |
| [0058](0058-model-standby-and-inference-arbiter.md) | Model standby when idle, and one arbiter for the model | Accepted |
| [0059](0059-control-center-summon-and-presence.md) | The companion as control center: HUD, Summon and honest presence | Accepted |
| [0060](0060-proactive-watches-and-inbox.md) | Proactive watches and an inbox, with a firewall for watch runs | Accepted |
| [0061](0061-approved-local-routines-and-reflex.md) | Approved local routines, and a reflex path for proven skills | Accepted |
| [0062](0062-customizable-shortcuts.md) | Customizable shortcuts | Accepted |
| [0063](0063-windows-app-catalog.md) | Windows app catalog: packaged apps, app search, and focusing running apps | Accepted |
| [0064](0064-automations-and-ask-later-queue.md) | Unified Automations view, structured routines, and the Ask-later queue | Accepted |
| [0065](0065-automation-authoring-and-scheduled-tasks.md) | Automation authoring, scheduled tasks and conversation invitations | Accepted |
| [0066](0066-one-approval-per-app-and-asking-the-user.md) | One approval per app, asking the user, and computer use that notices when nothing happened | Accepted |
| [0067](0067-using-the-real-mouse.md) | Using the real mouse: one real click when nothing happened, and "Use my mouse" (removed by ADR-0071) | Accepted |
| [0068](0068-mcp-marketplace.md) | MCP marketplace and one-click connection | Accepted |
| [0069](0069-windows-as-data-and-filling-forms.md) | Reading windows as data, and filling forms in one step | Accepted |
| [0070](0070-verified-actions-and-practice.md) | Task evidence, visual grounding and isolated practice | Accepted |
| [0071](0071-spas-own-pointer.md) | SPA's own pointer for computer use | Accepted |
| [0072](0072-resilient-recovery-anchored-context-and-verified-gates.md) | Resilient recovery, anchored context compaction, and verified gates | Accepted |
| [0073](0073-approval-floors-sensitive-files-and-what-spa-keeps.md) | Approval floors, sensitive files and what SPA keeps | Accepted |
| [0074](0074-memory-and-disk-budget.md) | A budget for the memory and disk SPA takes | Accepted |
| [0075](0075-one-end-for-every-task.md) | One end for every task, typed failures and safe recovery | Accepted |
| [0076](0076-long-pages-and-forms.md) | Reading long pages and forms | Accepted |
| [0077](0077-agent-profile-for-websites.md) | An agent profile for websites | Accepted |
| [0078](0078-your-own-oauth-app-and-service-accounts.md) | Your own OAuth app and service accounts | Accepted |
| [0079](0079-choosing-and-trusting-skills.md) | Choosing and trusting skills | Accepted |
| [0080](0080-packaging-folder.md) | A folder for the release build | Accepted |
| [0081](0081-seeing-the-whole-desktop.md) | Seeing the whole desktop, and showing the user what SPA saw | Accepted |

Open, undecided topics: [open-questions.md](open-questions.md).
