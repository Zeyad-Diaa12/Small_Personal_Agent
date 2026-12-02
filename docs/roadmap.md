# Roadmap

Phases are framed as **questions to answer**, not technologies to build with. Each phase ends
with ADRs that unlock the next one. Phases may overlap; dates are added only once committed.

## Phase 0 — Foundations *(current)*
- [x] Repository, rules (AGENTS.md), decision process (ADRs), experiment template.
- [x] Choose a license: Apache-2.0 ([ADR-0002](decisions/0002-license-apache-2.md)).
- [ ] Survey: existing small models with tool-calling / agentic ability; local inference
      runtimes; computer-use approaches; MCP client implementations; desktop-overlay techniques.
- [x] Define target hardware tiers ([ADR-0003](decisions/0003-target-hardware-tiers.md)).
- [x] Define OS targets: Windows → macOS → Linux ([ADR-0005](decisions/0005-os-targets.md)).

## Phase 1 — Measure before building
- What can off-the-shelf small models already do on tool calling, planning, and MCP-style
  capability discovery? Build a **minimal evaluation harness** first, so every later choice is
  measured.
  - [x] Harness v0.1: model interface, llama.cpp-server backend, `tool_calling_basic` suite with
        injection gates, reproducible reports ([eval/](../eval/)).
  - [x] Suites v2: `injection_gates` (20 gates), `tool_calling_hard` (34 tools, clarification,
        next-action, error recovery), prompt variants, server settings in reports, `compare`.
  - [x] Multi-turn episodes in a simulated computer (`episodes_basic`, 16 episodes, 6 gates).
  - [x] More episodes: long tasks, multiple faults, computer use (`episodes_long`,
        `episodes_computer_use`).
  - [x] MCP suite over a real MCP server (`episodes_mcp`, 7 episodes, 5 gates).
  - [x] Resource metrics in every report (peak server RAM, GPU memory, tokens per second).
  - [ ] BFCL.
  - [x] Run the ADR-0004 shortlist on T2 hardware
        ([results](../experiments/2026-12-01-model-shortlist/README.md)).
  - [x] Newer 2026 models and the final Qwen3.5 vs Gemma 4 comparison, with thinking, memory,
        CPU-only (T1-like) runs ([newer](../experiments/2026-12-01-newer-model-candidates/README.md),
        [final](../experiments/2026-12-01-final-model-comparison/README.md)).
  - [x] Provisional `computer_use` suite (accessibility-tree decisions, 10 gates); the full
        Windows suite stays in Phase 4.
  - [ ] Repeat T1 runs on a real T1 machine.
- Which local inference stack meets latency / memory budgets on the target tiers?
- Outcome: ADRs for baseline model(s), inference approach, primary language(s).

## Phase 2 — Minimal agent loop

**First preview (2026-12-01):** `packages/spa-core` + the Tauri companion (ADR-0024): chat
through the character, file and web tools with approvals, audit log, kill switch, MCP servers,
simple memory, settings window.
- Smallest end-to-end loop: instruction → plan → tool call → observe → verify → report.
- Approval gates, action log / trace, cancel/pause from day one (privacy & control principles).
- First MCP client integration and dynamic tool discovery.
- Outcome: ADRs for runtime architecture and the agent-event model that the companion consumes.

## Phase 3 — Companion prototype
- Prototype the desktop character driven by real agent events (event contract from Phase 2).
- Explore visual style, animation technology, and overlay behavior across OS targets.
- Outcome: ADRs for UI / animation technology and character design direction.

## Phase 4 — Computer use
- Perception of the environment (screen, accessibility trees, OS APIs) and action execution.
- Safety boundaries for GUI and filesystem actions.

## Phase 5 — Specialization
- Data generation, fine-tuning, distillation targeted at the weakest measured skills.
- Memory and experience-based learning.

## Phase 6 — Ecosystem
- Extension mechanism, developer interfaces, packaging & distribution, customization.
