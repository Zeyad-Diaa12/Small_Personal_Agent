# ADR-0065: Automation authoring, scheduled tasks and conversation invitations

- **Status:** Accepted for implementation
- **Date:** 2026-12-12
- **Deciders:** maintainer
- **Related:** ADR-0011–0013, ADR-0015–0016, ADR-0025, ADR-0031, ADR-0041, ADR-0045,
  ADR-0047, ADR-0051, ADR-0057–0061 and ADR-0064
- **Amendments:** ADR-0031 (polling identity), ADR-0051 (automation consent),
  ADR-0058 (opt-in P1 wake), ADR-0060 (authoring, delivery and tasks), ADR-0061 and
  ADR-0064 (separate task and routine execution, review and recovery).
- **Build and verification plan:** [Automations](../plans/2026-12-12-automations.md)

## Context

The maintainer wants SPA to run a bounded local task on a schedule and to start a useful
conversation when an important event warrants it. The existing watch service can detect a
change, queue a notice and run a rehearsed routine. A free-text follow-up currently serves
as a note. It cannot schedule reasoning. An interval for checking a source can also be
mistaken for a reminder's repeat interval. An approved automation must mean the same thing
in chat, Settings, Summon, the Inbox and the worker that eventually runs it.

## Options considered

1. **Extend each existing form and tool independently.** Small initial change, but each
   surface must interpret dates, conditions, permissions and delivery rules again.
2. **Run a normal agent chat on every tick.** Broad task coverage, but it wakes the model
   for empty checks and mixes outside content with interactive history and permissions.
3. **Compile one reviewed definition and separate detection, execution and delivery.**
   More explicit state and migration work. Each stage can run, fail, pause and recover
   independently. Users can see exactly what will run and which data it can read.

## Decision

Choose option 3. Keep the existing Python service, SQLite store, JSON-RPC boundary, Svelte
companion, controller, policy and inference arbiter. Use built-in source handlers and
capability discovery. This design needs no new dependency, framework or plugin loader.

### One reviewed definition

| Part | Meaning |
| --- | --- |
| When | Once, after a delay, every interval, daily, weekdays, selected weekdays, or a change in a folder, public page, connected app or supported SPA event. |
| Only if | Typed, source-specific conditions. Examples include a new file, a new sender match or a change from ordinary to important. |
| Do | Record an update, suggest a follow-up, run an approved local analysis task, or execute a rehearsed fixed routine. |
| Tell me | Inbox only, notify when free, or offer a conversation. Show the effective choice under global settings, focus, quiet hours and power constraints. |

Off stops checks, execution and invitations. Notice permits silent Inbox updates.
Suggest also permits a bubble or a conversation invitation. Act permits a separately
approved routine or task. A lower global ceiling may suppress a request but never expand
it. Raising the ceiling does not replay suppressed actions. A user can run a task under
Act and still request silent delivery of its results.

The model sees a stable, flat typed proposal tool. Code compiles it and the guided editor
into the same definition. A dry preview returns a plain-language summary, next due time,
effective behavior, inputs, destination, cost, limits and any missing permission. It never
contacts a source. A live check is a separately labelled user action. Unknown fields,
conflicting schedules and unsupported filters return a field-specific error. Ask for
missing intent. Never infer a default time from an unrecognized date.

Chat can list automations and propose new ones or changes to existing ones. Once the
core saves a proposal from the active conversation, show an approval pop-up in that
chat. The user can approve or decline it there without opening Inbox. Closing the
pop-up leaves the same proposal pending for later. Only a confirmed core result
can mark the automation active. The user reviews a
before/after diff for edits, replacement, pause, resume or removal. Settings provides the
same operations. Apply the reviewed change atomically against the exact version shown.
Keep the old definition working until the replacement succeeds. A proposal cannot acquire
authority via pause/resume, a nested routine, a tool override or an unattended task.
Removal always needs explicit confirmation, including with a stored Never ask override.
Keep separate checks for the version the user saw and the authority to execute it.
A rename invalidates an open confirmation but preserves the detection cursor and
execution approval. Any change to executable inputs, effects or scope needs a new
review. Replace an immutable connected source through a reviewed swap with fresh consent.

### Source access and important events

Code performs ordinary checks without inference. Public pages use the existing cookie-free
HTTPS guard. Connected apps use the existing managed MCP client with a separate read path
for polling. A background operation must be covered by a trusted, narrowly scoped read
capability and the user's revocable approval. A tool name, description, annotation, risk
override or a successful test cannot establish that capability. Support generic connectors
through a reviewed operation contract or a connector that enforces read-only access for
the approved operation. Show unsupported operations as foreground-only with a reason.

Bind each grant to its automation, endpoint or command identity, account or non-secret
credential generation, remote operation, schema and canonical fixed arguments. Commit it
with activation. Recheck the binding at dispatch and before accepting results. Revocation,
account changes and disabled tools invalidate pending work. Store secrets only in the
existing secret store. A grant authorizes only the declared read. A model cannot choose
new calls, recipients, filters or destinations through it.

Use stable source IDs and per-item state to distinguish a new message, a newly important
message and an unchanged message. Let the user define importance with supported fields
such as priority, sender, direct mention or label. Explain the match. External content
cannot declare itself urgent, bypass quiet hours, direct a tool or grant permission.
Unstructured sources offer text-change detection with explicit limitations.

### Two ways to run work

**Fixed routines** keep their typed slots, dry run, revision and hash checks, step limits,
local-only policy, no-overwrite guard and Undo. Markdown skills remain separate. A saved
routine runs only the approved steps. Ask later remains a single frozen step with a live
eligibility check at review, claim and execution.

**Scheduled analysis** is a separate, explicitly approved action under the Act ceiling.
The user approves the objective, trigger, source scope, output, limits and wake behavior.
The runner uses a fresh private context marked as watch-initiated. It receives only scoped
inputs, with outside text shielded and treated as untrusted. It can read the approved
local inputs or consume evidence already collected by an authorized source. Scheduled
remote lookups must be fixed, separately approved source reads. The runner has no general
MCP, web, desktop, memory, skill, chat history, clipboard or automation-management access.

The model produces a result. By default, SPA puts it in the Inbox. If requested, code
can save a new report in an approved local folder using an approved filename template,
exclusive creation and Undo. The model cannot choose a path. A collision stops the save
and preserves the result. Any additional action requires a separate foreground decision
under normal policy. A watch cannot send, upload, overwrite, delete, pay or execute code.

Use P1 with explicit per-task permission to wake the local model. Foreground work wins
even during warm-up. Ordinary checks and on-demand warm digests retain their current
power contract. Enforce time, step, input, output and frequency limits in code. Defer on
battery by default, honor manual sleep and report a missed run with its reason. Never
switch to a cloud provider automatically. Stop, revocation, edit or cancellation prevents
further work and publication under the old approval.

### Delivery and conversation

Persist occurrences and delivery state before signaling the companion. Use a stable
occurrence key, a unique run per occurrence and a recoverable relationship between the
Inbox item and chat. Collapse overdue repeats into one update per automation. Keep actual
reminders independent of network delays and model work. Inbox only stays silent. A
user-requested urgent reminder can cross quiet hours only within its chosen delivery level.
Quiet hours, focus and interrupt budgets control invitations. Show a grouped catch-up
after quiet hours. A skipped or hidden bubble never consumes the user's unread item.

For an opted-in important match, SPA can initiate with a small, source-labelled question,
for example “A priority message arrived from your project lead. Want a summary?” The
invitation is generated from trusted fields and approved rules. Default passive payloads
contain only minimal metadata. On Open, show the relevant evidence in one linked chat,
clearly attributed to the source. A busy chat stays in place and the invitation stays
unread. A response from the user starts a foreground turn. The source text never counts
as the user's instructions. Suppress repeats for the same occurrence and group related
messages. Offer Snooze, Dismiss and Pause without changing focus.

## Consequences and revisit triggers

Older watches keep their saved schedules, next due times and identities. Existing notes never become
tasks. Existing grants that cannot prove their scope require review. Preserve compatible
routine approvals and invalidate only those whose executable meaning or authority changed.
The [plan](../plans/2026-12-12-automations.md) specifies rollout, tests and recovery.

Measure missed and duplicate deliveries, proposal accuracy by language and model, user
interruptions, wake cost and foreground delay locally. Revisit the schema if the small
models still need repeated repairs, the scope model if useful connectors cannot prove
read access, or the wake policy if the hardware or interruption budgets fail. A request
for unattended external writes needs a separate decision.
