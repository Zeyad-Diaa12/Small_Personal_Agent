# agent/

The agent controller loop (ADR-0016) and its collaborators:
- `controller.py` — `Agent` lifecycle (`submit`, pause/resume/cancel/kill switch, approval waits)
  and top-level turn loop.
- `state.py` — `SessionState` (chat-scoped history, taint, loaded tools, pieces) and `TaskRun`
  (fresh per-task journal, grants, rejections, deadline).
- `guards.py` — `LoopGuard` (step/call budgets, repeated-error and repeated-result stoppers).
- `step_executor.py` — `StepExecutor` (schema validation → policy → approval → journaled run →
  post-step verification, recovery hints, tag shielding, and audit timing).
- `verifier.py` — deterministic post-step checks for built-in file and shell tools (ADR-0046).
- `recovery.py` — `ErrorClassifier`, normalized `error_signature`, and past-fix advisor (ADR-0046).
- `judge.py` — the two one-letter questions to the loaded model: which way a request probably
  goes, and whether a task worked, with the rules for retrying it once (ADR-0054).
- `learning/` — selective post-task reflection, memory patching, and quarantined skill drafting/patching (ADR-0047, ADR-0048).
- `context_pipeline.py` — `ContextPipeline` (budgeting, compaction, step folding, recall,
  screenshots, superseded reads, and history commits).
- `attachments.py` — checks the images and file paths the user attached to a message
  (ADR-0049).
- `proactive.py` — after a watch saw a change (ADR-0060, ADR-0061): the warm-only zero-tool
  digest, opening a notice in its own tainted chat, the routine rehearsal and the bounded Act run.
- `reflex.py` — work done without the model (ADR-0061): SPA's slash commands, `run_steps` for
  fixed policy-checked and verified steps, and the reflex compiler for proven skills.
- Supporting modules: `approvals.py`, `chats.py`, `compaction.py`, `context.py`, `events.py`,
  `pieces.py`, `prompt.py`, `recall.py`, `report.py`, `skills.py`, `tool_finder.py`, `undo.py`.

No tools or transport code here.
