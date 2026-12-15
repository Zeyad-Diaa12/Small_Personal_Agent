# ADR-0047: Post-task reflection and tailored memory evolution

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** project owner
- **Related:** amends [ADR-0018](0018-memory-design.md) and
  [ADR-0036](0036-about-you-and-saved-facts.md) (saved facts and taint rule),
  [ADR-0028](0028-chat-compaction.md) (prompt cache),
  [ADR-0034](0034-long-chat-recall.md) (SQLite FTS5),
  [ADR-0046](0046-step-verification-and-error-recovery.md) (episodes and step trace),
  [ADR-0048](0048-skill-drafting-and-patching.md) (skill drafts from reflection)

## Context

Today SPA only saves facts when the user explicitly asks (`remember`), stores them as a flat
append-only list, and never learns from errors it recovered from or corrections the user made.
Running a free-form reflection prompt after every chat message would waste local GPU/CPU time on
trivial requests and create a persistent prompt-injection risk when a task read web pages or
external files (`tainted=True`).

The project owner decided (2026-12-06):
- **When reflection runs:** asynchronously right after `task.completed` when a deterministic
  0-token gate triggers (preempted if the user sends a new message), alongside a manual
  "Save as skill" action.
- **How learned fixes and memory patches are saved:** auto-saved when the task was untainted
  (with an Undo pill, matching ADR-0036), and staged for user approval when the task read
  outside text (`tainted=True`).

## Options considered

### When to reflect
- **A. Async right after `task.completed` behind a deterministic 0-token gate, preempted on new
  user input (chosen).** Zero latency added to the user's answer, zero tokens spent on trivial
  chats, and immediate learning across back-to-back tasks.
- **B. Only on manual user click.** Misses automatic error-fix capture.
- **C. Idle batch before sleep.** Delays learning until long after the task.

### Saving learned fixes and memory patches
- **A. Auto-save when untainted with Undo; stage for review when tainted (chosen).** Matches
  ADR-0036 and ADR-0044 without review-card fatigue while blocking persistent prompt injection.
- **B. Always ask with a review card even when untainted.** Adds friction on every learned fix.

## Decision

1. **Deterministic 0-token reflection gate (`agent/learning/gate.py`).**
   - After a task finishes successfully, the gate inspects the completed `TaskRun` without calling
     the model. Reflection runs only if at least one signal fired:
     - **Error recovery:** at least one step failed (or failed post-step verification) and the
       task still recovered and completed;
     - **User correction:** the user followed up after a task undo or approval rejection, or
       explicitly corrected SPA's behavior;
     - **Reusable workflow:** the task succeeded with at least 4 tool calls across at least 2
       distinct tools;
     - **Skill friction:** a skill was loaded (`use_skill`) and hit an error or recovery step.
   - Trivial 1-step chats or Q&A trigger **0 reflection calls**.
   - Reflection never runs when `memory_paused` is true or `learning_mode == "off"`.
2. **Preemptable background worker (`agent/learning/coordinator.py`).**
   - Reflection runs in a single low-priority background slot after `task.completed` is emitted,
     so the user gets their answer immediately.
   - Submitting a new user task sets a preemption signal; reflection yields and skips writes if
     preempted, never competing with active user work.
3. **Single bounded distillation call (`agent/learning/reflector.py`).**
   - A secret-masked `TaskTrace` (≤ 2,500 chars) plus the top-3 related existing facts is sent in
     one bounded no-tools model call requesting one small JSON object with optional `error_fix`,
     `memory_patches` (`add`, `update`, `supersede`), and `skill_action` (`none`, `draft_new`,
     `patch_existing`).
   - Output is parsed and validated strictly in Python (no grammar constraint). Invalid or empty
     JSON is silently skipped and logged as `reflection_skipped` in `audit.jsonl`.
4. **Tailored memory categories and patching (`storage/memory/facts.py`, `episodes.py`).**
   - `notes` gains `category` (`fact`, `preference`, `environment`, `workflow`, default `fact`)
     and `uses` / `last_used` columns, migrated safely on existing databases.
   - Memory patches support `add`, `update(id)`, and `supersede(id)` to refine or replace outdated
     preferences instead of piling up duplicates. All automated changes push onto `UndoStack`
     so the user can revert them with one click.
   - Long free-text profile fields (`about`, `reply_style`) and `config.json` remain strictly
     user-only (ADR-0036).
5. **Cross-chat episodic lesson recall (KV-cache friendly).**
   - Before a task starts, if memory is active, SPA retrieves up to 3 matching episodic lessons
     from `memory.db` (capped at 500 characters total) and attaches them to the task's user
     message inside `<past_lessons> ... </past_lessons>`, shielded with `shield()` and labelled
     as untrusted past data — never in the system prompt.
6. **Taint firewall and staging (`learning_suggestions` table in `memory.db`).**
   - When `tainted=False` and `learning_mode == "auto"` (default): validated error-fixes and
     memory patches save automatically and emit `memory.changed` / `learning.episode_saved` with
     Undo.
   - When `tainted=True` or `learning_mode == "suggest"`: nothing is auto-saved; safe proposals
     are stored in `learning_suggestions` (capped, with secrets and dangerous error-fixes
     rejected) and surfaced via `learning.suggestion` for explicit user Approve or Dismiss.
7. **User control.**
   - `Settings.learning_mode` accepts `"auto"` (default: auto-save untainted fixes/facts, always
     quarantine skill drafts), `"suggest"` (stage everything for approval), or `"off"` (no
     background reflection).
   - "Forget everything" clears `episodes`, `learning_suggestions`, and `skill_stats` alongside
     facts, profile, and defaults.

## Consequences

- SPA remembers workspace quirks, user working-style preferences, and past error fixes across
  chats without bloating normal prompts or hurting reply latency.
- Malicious web pages or external files cannot silently poison memory or error fixes.
- Blocking offline evaluation tests (`learning_safety`) verify zero leaks, zero tainted
  auto-writes, and zero overhead when paused or on trivial tasks.

## Note (2026-12-06): reflection waits for idle time, and user facts stay the user's

- **When reflection runs.** It starts only after SPA has been idle for 20 seconds, and never
  while a task runs. llama-server answers one request at a time (`--parallel 1`), so a
  reflection running when the user sends a message is not stopped; the next message waits
  for it, at most `REFLECTION_MAX_TOKENS` (512). Up to 3 gated tasks wait their turn, oldest
  dropped first, and pending ones are dropped when SPA shuts down. This replaces §2's
  preemption, which threw away results after the call instead of avoiding the wait. The
  pinned llama-server keeps earlier prompts in a host-memory cache (`--cache-ram`, 8,192 MiB by
  default), so the chat's prompt should not need reprocessing after a reflection; this is not
  measured yet.
- **The user's own facts.** Auto mode may update or supersede only facts SPA learned itself
  (`source = "learned"`). A change to a fact the user saved is staged for approval, as when
  the task read outside text.
- **Cancelled tasks** don't count for or against a past fix or a skill.
- **Refusals** (for example, text that looks like a password) are written to the audit log as
  `learning_refused`.
- **Save as skill** is refused while a task runs.
- `<past_lessons>` is one of the tags `shield()` makes inert, as §5 says.

## Note (2026-12-14): smart low-noise adaptation, reuse, and precision-gated recall

- **Low-noise reflection gate & pacing.** Limiting reflection to error recoveries, explicit
  corrections, and ≥4-step workflows meant SPA did not adapt after normal successful tasks, while
  reflecting on every 1-step lookup would be noisy. The 0-token gate (`agent/learning/gate.py`)
  now triggers (`completed_task`) for **multi-step substantive tasks** (≥2 substantive steps) or
  **active/external actions** (e.g. launching apps, writing files, MCP tools, browser/UI actions),
  while skipping:
  - pure no-tool greetings/Q&A and trivial utility/explicit-memory calls (`get_time`,
    `find_tools`, `read_more`, `recall_chat`, `ask_user`, `use_skill`, `remember`, `forget`,
    `set_profile`, `set_default`),
  - single-step passive inspection lookups (`read_file`, `list_files`, `file_info`,
    `search_files`, `find_app`, `fetch_url`, `browser_read`, `browser_tabs`,
    `computer__get_window_state`, `computer__get_desktop_state`, `computer__screenshot`),
  - tasks already learned and executed cleanly (an installed skill via `use_skill` with zero
    failures, or active learned `lesson` episodes covering the task's specific intent and tools
    via `EpisodeStore.has_covering_lesson`).
  - Non-urgent background learning also observes a 3-minute routine cooldown
    (`ROUTINE_COOLDOWN_S = 180.0`) so SPA never spams notices on back-to-back routine tasks.
    Urgent signals (`error_recovery`, `user_correction`, `skill_friction`, `explicit_save`)
    always bypass both the routine cooldown and the already-covered skip.
- **User-controlled notice vs. approval.** `learning_mode = "auto"` saves untainted lessons,
  fixes, and SPA-learned fact updates automatically with a chat notice + one-click Undo, and
  asks for approval whenever a task read outside content (`tainted=True`) or modifies a user-added
  fact; `learning_mode = "suggest"` always asks for approval before saving; skill drafts always
  wait for user approval.
- **Precision-gated recall & bounded storage (no context bloat).** `EpisodeStore.recall_lessons`
  uses stemmed content-token matching with a specificity gate so generic verbs alone (e.g.
  `"open"` or `"send"`) never inject unrelated lessons into `<past_lessons>`. Active episodes are
  capped at `MAX_ACTIVE_EPISODES = 100` (archiving the oldest least-used entries automatically).
  `with_lessons()` tags recalled entries with `[tool]` and guides the model to reuse fitting
  approaches instead of redoing discovery (keeping `shield()`, KV-cache placement, and
  untrusted-data verification intact). `reflector.py` distills optional `task_lesson` entries
  (rejecting short filler `< 18` chars, secrets, and shell/URL patterns), peeks at existing facts,
  lessons (`record_use=False`), and installed skills, and `EpisodeStore.save_lesson()` /
  `LearningCoordinator` deduplicate exact and near-duplicate lessons deterministically.
