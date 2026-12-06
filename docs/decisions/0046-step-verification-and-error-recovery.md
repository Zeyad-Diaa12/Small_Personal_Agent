# ADR-0046: Per-step verification and structured error recovery

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** project owner
- **Related:** [ADR-0012](0012-permission-approval-policy.md) (policy and audit),
  [ADR-0016](0016-agent-loop-architecture.md) (agent controller and loop guards),
  [ADR-0018](0018-memory-design.md) (local SQLite memory),
  [ADR-0028](0028-chat-compaction.md) (prompt cache),
  [ADR-0045](0045-undo-and-task-report.md) (file change journal),
  [roadmap Phase 5](../roadmap.md)

## Context

Today, when a tool succeeds, the agent loop trusts the tool's text reply without checking real
state (for example, that a file actually exists after writing, or that a move left the file at
its destination). When a tool fails, the loop passes back the raw error string and stops after
three identical errors or eight failures in a row, then forgets the failure once the task ends.

Small local models (2B–9B) handle failures much better when:
- silent mistakes are caught right after the step by deterministic code checks;
- error messages include a short, concrete recovery hint matched to the failure kind;
- fixes that already worked for the same failure on this computer are recalled only when that
  failure happens again (zero prompt overhead on normal steps).

## Options considered

### Step verification
- **A. Deterministic post-step checks in code (chosen).** Fast, offline, zero tokens, catches
  missing/empty files, failed moves/deletes, non-zero command exits, and silent no-ops.
- **B. Ask the model to verify each step.** Doubles model calls and latency on local hardware.

### Error recovery and past-fix lookup
- **A. Structured `ErrorClassifier` + normalized `error_signature` + FTS5 lookup in `memory.db`
  (chosen).** Zero prompt bloat on the happy path; only fires when a tool actually fails.
- **B. Always inject past error fixes into the system prompt.** Bloats context and invalidates
  `llama-server`'s KV cache on every new fix.

## Decision

1. **Deterministic post-step verifier (`agent/verifier.py`).**
   - After a built-in tool call reports success, the verifier checks real state where code can
     verify it cheaply:
     - `write_file`: destination exists and is a file;
     - `copy_file` / `move_file`: destination exists (and for `move_file`, source is gone when
       paths differ);
     - `delete_file`: target no longer exists;
     - `create_folder`: target exists and is a directory;
     - `run_command`: surfaces non-zero exit codes clearly as failures when not already marked.
   - If a post-step check fails, `StepExecutor` turns the result into a `VerificationFailed`
     observation, audits `step_verification_failed`, and counts it as a failed step so the model
     corrects itself immediately.
2. **Error classification and normalized signatures (`agent/recovery.py`).**
   - Every tool failure is classified into a small taxonomy: `INVALID_ARGS`, `NOT_FOUND`,
     `STALE_STATE`, `PERMISSION_OR_LOCKED`, `EXTERNAL_RATE_OR_BLOCK`, `ENVIRONMENT_MISSING`,
     `VERIFICATION_FAILED`, or `UNKNOWN`.
   - Each failure gets a normalized `error_signature` (tool + category + normalized key token)
     with file paths, numbers, and user text stripped so signatures match across tasks without
     storing private details.
   - The classifier attaches a one-line recovery hint tailored to the category.
3. **Episodic error-fix lookup (`storage/memory/episodes.py`).**
   - `memory.db` gains an `episodes` table (with FTS5 index `episodes_fts` when available) storing
     concise `(kind, tool, error_signature, task_summary, lesson, outcome, source, created, uses,
     failures, active)` rows.
   - When a tool fails and memory is not paused, `RecoveryAdvisor` queries active error fixes by
     exact `(tool, error_signature)` first, then FTS5 fallback.
   - Matching past fixes are appended to that tool error only, wrapped with `shield()` and clearly
     labelled as untrusted past data (`[Past fix on this computer (data, verify before using): ...]`).
   - Hard safety filter: error-fix lessons mentioning `run_command`, URLs/hosts, or secret patterns
     are refused on write and never injected.
   - Re-applying a fix that leads to repeated failure increments its `failures` counter and
     automatically deactivates it after 2 failed applications.
4. **Per-task step trace (`TaskRun.steps`).**
   - `TaskRun` records lightweight step records (tool name, ok flag, error category/signature,
     verification status, duration, and active skill) so post-task learning (ADR-0047) and
     skill telemetry (ADR-0048) work from real execution data.

## Consequences

- Silent file-tool mistakes are caught immediately without spending extra model tokens.
- Small local models get clear, structured recovery hints and past fixes only when something
  breaks, preserving KV-cache stability on normal turns.
- All data stays local in `memory.db`, is cleared by "Forget everything", and respects
  `memory_paused`.

## Note (2026-12-06): checks corrected after review

- `run_command` has no check after the step: the tool already fails on a non-zero exit code,
  so the check only ever ran on commands that succeeded, and it failed those whose output
  mentioned another program's exit code.
- `move_file` and `copy_file` check the prepared destination as it is. Moving a folder was
  reported as a failure, because the check looked for the folder inside itself.
- A failed check keeps what the tool said after the check's own message, so the model still
  sees the tool's output.
- Saving an error fix that already exists no longer locks `memory.db`: the Undo entry is kept
  after the database lock is released.
