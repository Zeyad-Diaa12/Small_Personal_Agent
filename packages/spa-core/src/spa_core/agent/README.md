# agent/

The agent controller loop (ADR-0016) and its collaborators:
- `controller.py` — `Agent` lifecycle (`submit`, pause/resume/cancel/kill switch, approval waits)
  and top-level turn loop. On failure, handoff or an unconfirmed click, later calls from the
  same response get explicit skipped results with their original tool-call IDs. A skipped
  call consumes no execution slot.
- `tool_finder.py` — ranks connected tools against the current instruction. Above 12 external
  tools, up to four matches stay inline. Search covers inline and deferred tools, and a short
  name must identify one tool across all services. Bounded pages list required inputs and a
  continuation offset. Loading never grants permission.
- `service_task.py` — keeps the current request, live capability matches and short connection
  hints together (ADR-0072). Discovery pauses a batch so the next decision can use its results.
  For recognized service requests, the selection must be referenced to enter the prompt.
  A relevant clarification can reuse it in RAM for up to five minutes after a question.
  Explicit desktop and browser choices take precedence. SPA checks a requested source URL against
  user input or observed results for supported content fields. This checks presence and provenance,
  without guaranteeing that a search result identifies the exact source the user intended.
- `state.py` — `SessionState` (chat-scoped history, taint, loaded tools, pieces) and `TaskRun`
  (fresh per-task journal, grants, rejections, deadline).
- `ending.py` — `TaskEnd` and `close_task`, which every task ends in (ADR-0075): it saves the chat
  with a closing note written by code and marks the run.
- `bounded.py` — `BoundedBackend`: a model call that Stop and the task's time limit can end, also
  when the model server hangs.
- `guards.py` — `LoopGuard` (step/call budgets, repeated-error and repeated-result stoppers).
  Repeated selection cycles and potentially committed writes are tracked per task.
  The latter survive reads, unrelated writes and changed submit control numbers.
  A successful change allows a new verification read without clearing duplicate action checks.
- Under ADR-0070, `judge.progress` adds a bounded status note to the next decision.
  Its source survives context folding. An unconfirmed effect makes the outcome unsure,
  including when the model ends with a question. A generic external call may lack
  enough independent evidence for certification. Screenshot access lasts one decision.
- `step_executor.py` — `StepExecutor` (schema validation → policy → approval → journaled run →
  post-step verification, recovery hints, tag shielding, and audit timing). It also holds a
  loaded skill's `allowed-tools` to what runs, and marks the chat when an unchecked skill's text
  comes in (ADR-0079).
- `verifier.py` — deterministic post-step checks for built-in file and shell tools (ADR-0046).
- `recovery.py` — `ErrorClassifier`, normalized `error_signature`, and past-fix advisor (ADR-0046).
- `judge.py` — the two one-letter questions to the loaded model: which way a request probably
  goes, and whether a task worked, with the rules for retrying it once (ADR-0054). It uses
  executor status for each call and records unresolved endings as unsure.
- `learning/` — selective post-task reflection, memory patching, and quarantined skill drafting/patching (ADR-0047, ADR-0048).
- `context_pipeline.py` — `ContextPipeline` (budgeting, compaction, step folding, recall,
  screenshots, superseded reads, and history commits).
- `attachments.py` — checks the images and file paths the user attached to a message
  (ADR-0049).
- `proactive.py` — after a watch saw a change (ADR-0060, ADR-0061): the warm-only zero-tool
  digest, opening a notice in its own tainted chat, the routine rehearsal and the bounded Act run.
- `skill_match.py` — which turned-on skills a message is about, picked by code (ADR-0079).
  `tests/agent/skill_practice*.json` are its made-up practice messages.
- `reflex.py` — work done without the model (ADR-0061): SPA's slash commands, `run_steps` for
  fixed policy-checked and verified steps, and the reflex compiler for proven skills. A reflex
  runs only while its skill has the files it was learned from (ADR-0079).
- Supporting modules: `approvals.py`, `chats.py`, `compaction.py`, `context.py`, `events.py`,
  `pieces.py`, `prompt.py`, `recall.py`, `report.py`, `skills.py`, `undo.py`.

No tools or transport code here.
