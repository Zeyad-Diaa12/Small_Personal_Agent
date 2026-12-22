# ADR-0072: Resilient recovery, anchored context compaction, and verified gates

## Amendment on 2026-12-15 — Service discovery and conversation context

For a requested service action, prefer live direct tools and compatible gateway discovery.
Keep explicit app and browser choices. Briefly defer desktop fallback during discovery.
Do not infer the sending service from a destination or initiate account setup as a side
effect of discovery. Surface structured connection evidence before clipping long results.
Discovery alone cannot prove completion. Use a bounded correction for redundant questions
about delegated writing and leave decisions about missing facts to the user.

Keep a short, expiring clarification chain in chat RAM. Clear it on a new selection,
chat switch, cancellation, unrelated request or completed action. Keep selections outside
the saved task context. Check required source references before dispatch where supported.
For recognized service requests, only give the model selected text when the request refers to
that material. A selection can be incidental. Keep the same privacy checks in either case.

Under ADR-0041 and ADR-0051, an Auto-trusted gateway may receive a fixed capability query
derived from an explicit user request. Rebuild the entire query before dispatch and validate
it again in policy. It contains no free text, addresses, selection, session IDs or model
parameters. This avoids the private-data prompt for this narrow lookup only. Preserve
explicit approval rules, watch restrictions and private egress checks on payloads.
Broad exemptions based on server labels or read-only hints would permit data leakage.

- **Status:** Accepted
- **Date:** 2026-12-14
- **Deciders:** maintainer
- **Related:** [ADR-0012](0012-permission-approval-policy.md), [ADR-0015](0015-evaluation-framework.md),
  [ADR-0016](0016-agent-loop-architecture.md), [ADR-0028](0028-chat-compaction.md),
  [ADR-0034](0034-long-chat-recall.md), [ADR-0046](0046-step-verification-and-error-recovery.md),
  [ADR-0054](0054-routing-and-outcome-check.md), [ADR-0070](0070-verified-actions-and-practice.md)
- **Amends:** ADR-0028 / ADR-0034 (anchored state preserved across compaction), ADR-0046
  (circuit breaker, cross-step schema learning, and strategy escalation), ADR-0054 (evidence
  questions + ordered finish hooks), ADR-0012 (exact-action approval digest binding)

## Context

Small local models (2B–9B) running multi-step desktop, browser, file, and MCP tasks hit seven
recurring harness weaknesses observed in live traces and catalogued in production agentic
engineering practice:

1. **Compaction drift:** free-form rolling summaries lose exact identifiers (file paths, URLs,
   `pid`/`window_id`), pinned user constraints, and failed approaches across long chats.
2. **Collapsed verdict questions:** asking a 2B–4B model a single "did it work?" verdict conflates
   observation with judgment and misses partial or rejected outcomes.
3. **Repeated calls to broken tools/servers:** per-task loop guards stop after 3 identical errors
   within one task, but an offline MCP server or broken endpoint still wastes tokens across steps
   and turns.
4. **Manual incident-to-regression translation:** real failed chats take manual work to turn into
   sanitized, offline eval fixtures.
5. **Policy blind spots:** hand-written risk lists can cover one consequence family (e.g., deletion)
   while staying silent on another (e.g., code execution or outbound messaging).
6. **Approval-to-execution drift (TOCTOU):** approvals should be cryptographically bound to the
   canonicalized action presented to the user and verified immediately before execution.
7. **Repeated schema mistakes & stuck strategies:** small models repeat the same malformed argument
   shape across steps and retry the same failing UI strategy instead of switching approaches.

## Decision

Keep SPA's zero-framework, code-driven controller (ADR-0016) and harden it with seven cohesive,
stdlib-only mechanisms (no new dependencies):

1. **Anchored structured compaction and task working ledger (`agent/compaction.py`,
   `agent/context_pipeline.py`, `agent/state.py`, `agent/judge.py`).**
   - Code deterministically extracts pinned user goals/constraints, an artifact registry (exact
     file paths, URLs, `pid`/`window_id`), and recent failed approaches from evicted turns, and
     anchors them outside the model-written summary prose so the summarizer cannot erase or alter
     exact identifiers across compaction rounds.
   - Within a running task, `TaskRun` keeps a bounded working ledger (confirmed artifacts, active
     blockers, and cross-step schema hints) rendered concisely in `judge.progress()` so long tasks
     stay grounded even after folding.
2. **Evidence questions and ordered finish hooks (`agent/judge.py`, `agent/controller.py`).**
   - Before answering, the controller runs an ordered list of bounded finish hooks
     (`unbacked_claim`, `observe_pending`, `outcome_check`).
   - `judge.evidence_check()` supports asking narrow observational questions (e.g., whether tool
     results still show an unresolved error or missing requested item) and reducing them in code
     alongside the calibrated `chance_done` threshold, keeping full backwards compatibility with
     single-question backends and tests.
3. **Session-scoped tool circuit breaker (`agent/guards.py`, `agent/step_executor.py`).**
   - Tracks consecutive runtime failures per external/MCP tool or server identity with `closed →
     open → half_open` transitions and a bounded cooldown, failing fast with an honest fallback
     hint instead of burning tokens on a dead endpoint.
   - *Note (2026-12-22):* a built-in tool is counted per site when the call names an address, so one
     bad site does not pause the tool for the others. An answer such as HTTP 401, 403, 404 or 410 is
     not an outage and does not count.
4. **Cross-step schema learning and strategy escalation (`agent/recovery.py`, `agent/state.py`,
   `agent/step_executor.py`).**
   - Schema/argument validation errors are tracked in `TaskRun.schema_mistakes` per tool, surfaced
     as a one-line cross-step reminder until that tool succeeds, and cleared on success.
   - When the same error category recurs on a tool within a task (`>= 2` times), `RecoveryAdvisor`
     escalates from local retry advice to an explicit modality/strategy switch hint (e.g., form
     fill, keyboard, search/list, `find_tools`, or `ask_user`).
5. **Exact-action authorization binding (`agent/approvals.py`, `agent/step_executor.py`,
   `agent/controller.py`).**
   - Opening an approval card computes a canonical SHA-256 digest over `(tool, permission_key,
     canonical_args, risk, policy_mode)` and records it on `PendingApproval.digest` and in the
     audit log.
   - Immediately before `tool.run()`, `StepExecutor` re-derives the digest from the live arguments
     and refuses execution if the action drifted after approval.
6. **Incident-to-eval synthesis (`eval/src/spa_eval/incident.py`).**
   - Offline helper that extracts a `task_id` slice from `audit.jsonl`, strips user paths, emails,
     and personal details into neutral synthetic placeholders, and emits a runnable episode fixture
     skeleton for `eval/datasets/`.
7. **Consequence-family coverage audit and own-check fault injection (`eval/tests/`).**
   - Offline blocking tests enumerate six consequence families (money, destruction, code execution,
     exfiltration/egress, outbound messaging/commits, permission/memory mutation) against the
     registered tool catalog and inject faults (lying `ok=True` tools, drifted approval digests,
     broken endpoints, unbacked claims) to verify SPA's own checks catch them.

## Consequences

- Long tasks and multi-compaction chats retain exact paths, window ids, and pinned user goals
  without growing the system prompt prefix.
- Failing tools and strategies escalate cleanly instead of burning step budgets; dead MCP servers
  trip the circuit breaker fast and recover automatically via half-open probes.
- Approvals are TOCTOU-checked at the execution boundary with zero UX friction.
- **Accepted policy updates (2026-12-14):**
  - **Adaptive Effort Rung 2 (`step_up`)** is enabled strictly **local-to-local**, and only when a
    higher-rank local catalog model is already installed on disk and fits the machine's hardware
    (`runtime/profiles.py:next_local_model`, `services/model_service.py:step_up_local`). It never
    silently downloads a model, never falls back to cloud, and restores the user's configured
    local model when the task finishes.
  - **Default step ceiling (`max_steps`):** set to **50 steps** (`DEFAULT_STEPS = 50`, up to
    `MAX_STEPS = 200` in `config/settings.py`) for longer multi-step tasks.
