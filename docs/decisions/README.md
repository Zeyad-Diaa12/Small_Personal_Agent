# Decision records (ADRs)

Every significant technical or design decision is recorded here as an
**Architecture Decision Record**. See [ADR-0001](0001-record-architecture-decisions.md).

## Process

1. Pick the next number. Copy [0000-template.md](0000-template.md) to `NNNN-short-title.md`.
2. Fill in context, options, and a recommendation. Status: `Proposed`.
3. Link supporting experiments (`experiments/...`) and research (`docs/research/...`).
4. After review, set status to `Accepted` (or `Rejected`), and update
   [open-questions.md](open-questions.md).
5. ADRs are never deleted or rewritten after acceptance. To change a decision, write a new ADR
   that **supersedes** the old one and mark the old one `Superseded by ADR-XXXX`.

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

Open, undecided topics: [open-questions.md](open-questions.md).
