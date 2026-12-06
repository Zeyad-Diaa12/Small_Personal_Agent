# agent/

The agent controller loop (ADR-0016) and its collaborators:
- `controller.py` — `Agent` lifecycle (`submit`, pause/resume/cancel/kill switch, approval waits)
  and top-level turn loop.
- `state.py` — `SessionState` (chat-scoped history, taint, loaded tools, pieces) and `TaskRun`
  (fresh per-task journal, grants, rejections, deadline).
- `guards.py` — `LoopGuard` (step/call budgets, repeated-error and repeated-result stoppers).
- `step_executor.py` — `StepExecutor` (schema validation → policy → approval → journaled run →
  tag shielding and audit timing).
- `context_pipeline.py` — `ContextPipeline` (budgeting, compaction, step folding, recall,
  screenshots, superseded reads, and history commits).
- Supporting modules: `approvals.py`, `chats.py`, `compaction.py`, `context.py`, `events.py`,
  `pieces.py`, `prompt.py`, `recall.py`, `report.py`, `skills.py`, `tool_finder.py`, `undo.py`.

No tools or transport code here.
