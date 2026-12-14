# Open questions register

Everything listed here is **undecided**. Do not assume an answer in code or docs.
When a question is resolved, write an ADR and move the row to **Resolved** with a link.

## Open

| ID | Question | Area | Notes / candidate directions |
|----|----------|------|------------------------------|
| Q-002 | Which base model(s) and parameter count(s)? | Model | Criteria and shortlist set in [ADR-0004](0004-base-model-selection-process.md). Phase 1 narrowed it to **Qwen3.5 (2B/4B/9B) and Gemma 4 (E2B/E4B)**, both kept and used side by side ([comparison](../../experiments/2026-12-01-final-model-comparison/README.md)); final pick after the fine-tuning pilot, which comes after the rest of the harness |

Related to Q-002, the [offline action selection pilot](../../experiments/2026-12-14-verified-actions/README.md)
checks generator labels before comparing models. It does not rank the candidates.

## Resolved

| ID | Question | Decision |
|----|----------|----------|
| Q-021 | May users run SPA on cloud models? | Yes, when they turn it on: OpenRouter (API key) and the ChatGPT plan; no Claude or Google subscriptions (their terms forbid it); local stays the default: [ADR-0043](0043-cloud-model-providers.md) |
| — | How do we record decisions? | [ADR-0001](0001-record-architecture-decisions.md) |
| Q-001 | Which open-source license? | Apache-2.0 for code and docs, DCO for contributions; weights decided separately: [ADR-0002](0002-license-apache-2.md) |
| Q-004 | What are the target hardware tiers? | Three tiers (T1 Light, T2 Standard as the main target, T3 Enhanced): [ADR-0003](0003-target-hardware-tiers.md) |
| Q-005 | Which operating systems, in what order? | Windows → macOS → Linux (X11, then Wayland), with OS code behind a platform layer: [ADR-0005](0005-os-targets.md) |
| Q-006 | Which programming language(s)? | Python (≥3.12) for core, training and eval; companion is a separate process (Rust + TypeScript via Tauri, ADR-0014): [ADR-0006](0006-languages-and-python-tooling.md) |
| Q-003 | Which local inference engine? | llama.cpp (GGUF) for running on devices, Transformers for training/eval, all behind the model interface; confirmed by Phase 1 benchmarks: [ADR-0007](0007-inference-engine.md) |
| Q-020 | Monorepo or several repositories? | One repository; area folders added when their first code arrives; uv workspace for Python: [ADR-0008](0008-monorepo.md) |
| Q-017 | Where do weights, datasets and checkpoints live? | Hugging Face Hub (private until published), checkpoints local, no Git LFS: [ADR-0009](0009-artifact-storage.md) |
| Q-019 | Code style, lint, format, CI tooling | uv, ruff, pytest ([ADR-0006](0006-languages-and-python-tooling.md)); GitHub Actions, pyright, pre-commit: [ADR-0010](0010-ci-type-checking-pre-commit.md) |
| Q-008 | Tool description format | MCP tool definitions plus an `spa` block (risk, side effects, data egress, companion state), schema-validated calls: [ADR-0011](0011-tool-description-format.md) |
| Q-011 | Permission / approval policy | Per-risk defaults, scoped grants, allowed areas, audit log, kill switch, user-only authority: [ADR-0012](0012-permission-approval-policy.md) |
| Q-012 | Agent-event contract | JSON-RPC 2.0 events and commands over a locked-down localhost WebSocket (token, origin check, 127.0.0.1 only): [ADR-0013](0013-agent-event-contract.md) |
| Q-013 | Companion UI technology | Tauri (Rust shell, TypeScript + canvas for the character); PySide6 as fallback: [ADR-0014](0014-companion-ui-tauri.md) |
| Q-016 | Evaluation framework | Own harness in `eval/` with a core suite (tools, multi-step, MCP, safety gates, resources) plus selected public benchmarks starting with BFCL: [ADR-0015](0015-evaluation-framework.md) |
| Q-007 | Agent loop architecture | Code-driven controller: plan, per-step ReAct, verify, recover, hard budgets; no agent framework: [ADR-0016](0016-agent-loop-architecture.md) |
| Q-009 | Computer-use perception | Ladder: direct API/tool → accessibility tree (UI Automation) → vision (T2/T3 only); screenshots never stored: [ADR-0017](0017-computer-use-perception.md); accessibility tree through cua-driver: [ADR-0026](0026-computer-use-cua-driver.md) |
| Q-010 | Memory design | Working/episodic/semantic/procedural memory in local SQLite + sqlite-vec, budgeted retrieval, secrets never stored, full user control: [ADR-0018](0018-memory-design.md) |
| Q-015 | Training methodology | LoRA SFT on distilled + verified data, then DPO; RL later; TRL/PEFT; trained on cloud notebooks with thin launchers and resumable checkpoints: [ADR-0019](0019-training-methodology.md) |
| Q-018 | Packaging and distribution | Tauri installer with the Python core as a frozen sidecar, models downloaded on first run after confirmation, signed user-approved updates: [ADR-0020](0020-packaging-distribution.md) |
| Q-014 | Character design and art style | Original pixel-art humanoid (48×48, [ADR-0023](0023-companion-sprite-size.md)) with a neutral identity, core state set, sprite sheets + JSON, event-driven only: [ADR-0021](0021-character-design-direction.md) |
