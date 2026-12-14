# Automations from setup to follow-up

**2026-12-12 · Implementation in progress** under [ADR-0065](../decisions/0065-automation-authoring-and-scheduled-tasks.md).
This is a review of the working tree based on `1e80b12`, including the pending watch,
routine, Inbox, Summon and editor changes. The checkboxes below are implementation work.
Current guarantees come from [ADR-0060](../decisions/0060-proactive-watches-and-inbox.md),
[ADR-0061](../decisions/0061-approved-local-routines-and-reflex.md) and
[ADR-0064](../decisions/0064-automations-and-ask-later-queue.md).

## Implementation checkpoint, 2026-12-12

The developer preview includes chat approval, versioned replacement, editing active
automations, confirmed removal, grouped delivery with receipts, source-specific checks,
the guided editor, and local task scheduling. The [quick start](../windows-quick-start.md)
describes how to use these features. Checkmarks below indicate implemented work. Remaining
unchecked items include partial implementations with acceptance work outstanding.

- **Connected reads** use a reviewed operation contract. The integration suite exercises
  a synthetic MCP server over a real local transport. No production mail or messaging
  operation is registered. Qualify each provider, account identity, schema, continuation
  and revocation path before enabling it. Do not infer a read grant from a tool name.
- **Scheduled analysis** supports one bounded local generation, one optional short text
  input and a new optional report. A raw file above 64 KB or a prompt exceeding the
  model request budget is refused. An interrupted claim stays terminal and the Inbox
  advises checking the result. Automatic reconciliation of interrupted file operations,
  deferred retries and hardware-tier measurements remain open.
- **Visual checks** used synthetic data, a temporary core and a stub Tauri bridge in
  Edge. Walk and Sleep were centered, the menu cleared the character and the removal
  flow worked at 840 × 720. Native mixed-DPI edges still need verification.
- **Release checks** include the Python suite, Rust tests, Node tests, Svelte, Vite,
  Ruff and Pyright. Windows skipped one symlink test for insufficient privileges.
  Production model accuracy, multilingual requests and real connector behavior need
  separate evaluation.

## Baseline before implementation

| User intent | Earlier preview | Target |
| --- | --- | --- |
| Remind me every minute | Repeating, daily, delayed and dated reminders exist. Repeats use clock buckets and checks slow on battery. | First ring one full interval after activation, visible next ring, weekdays and weekly schedules. |
| Find, change or replace a reminder | Chat lists and removes watches. Settings edits active watches. Replacement can lose the original. | One reviewed edit from either surface. Preserve the old one until the change succeeds. |
| Tell me when something important arrives | Connected tools can be polled. New IDs are detected in some result formats. A grant alone cannot prove a tool only reads. | Approved, scoped read with explicit matching rules, coverage and detection delay. One useful invitation per change. |
| File new documents | Rehearsed local routines and a queue for individual approvals exist. A different file can replace the observed one. | Prove the original file is still there, retain the report and Undo through refresh and restart. |
| Summarize new documents each weekday | A follow-up note, a click-to-summarize digest and a fixed routine cannot run that task. | A separately approved, bounded local job with Inbox output or a new report. |

Keep the original design's flat model input, shared source descriptions, offline preview
and guided form. Reuse the existing edit form, list/remove tools, service, sensors and
Node tests. Avoid duplicating validation in Svelte or adding a speculative format version.
Keep internal watch IDs and the existing Settings route. Use “automation” in the UI.

## 1. Close release blockers before broadening access

### 1A. Approval and lifecycle

- [ ] In `tools/builtin/watches.py` and `services/watch_service.py`, allow only typed fields
  for the chosen source. Reject hidden routine steps, grants, state, unknown fields,
  invalid types and privilege changes in all proposal and update paths. Tag proposal
  creation as a persistent local change. Keep background tasks out of management tools.
- [x] Enforce transitions in the service and store. Proposed items allow review, edit or
  discard only. Pause/resume must never activate a proposal, clear a hold or revive a
  completed occurrence. Resolve holds by checking the cause again. Rescheduling a
  completed timer explicitly starts a new schedule. Show the effective global ceiling.
- [x] In `policy/rules.py`, require explicit removal approval before per-tool overrides.
  Use an internal version for all user-visible definition and status changes, distinct
  from the revision for executable scope. In `storage/watches.py`, compare the reviewed
  version and apply the mutation in one transaction for chat, Settings and Inbox alike.
  Bind the preview to the full ID. A stale confirmation returns a fresh diff.
- [ ] Review the live folder, source and permission state at dispatch and completion.
  Stop, Off, pause, edit and delete invalidate outstanding work. Prevent an old worker
  from publishing after restart. Retain prior run reports and accessible Undo.

**Blocking tests** in `test_watch_chat_tools.py`, `test_watch_service.py` and RPC tests
must cover a hidden routine, proposal → pause → resume, Never ask, duplicate or ambiguous
names, short-ID collisions, simultaneous edits, a rename during deletion and double clicks.
No side effect may occur on rejection. Polling progress alone must not stale an edit.

### 1B. File actions and Ask later

- [ ] In `fs_sensor.py`, `agent/proactive.py` and `tools/changes.py`, carry observed file
  identity and version through rehearsal, queuing and execution. Verify identity, size,
  modification and any recorded fingerprint against the file being moved. Use a safe
  handle or equivalent atomic protection against swaps at the write boundary. If proof
  is unavailable, stop. Recheck allowed roots, links, volume and destination collision.
- [ ] Use one eligibility check for listing, claiming and executing a parked step. Include
  dismissal of its parent, expiry, global Off, Stop, pause, changed evidence, revision,
  routine hash, current policy and duplicate claims. Never reinterpret a frozen argument.
- [ ] Bind rehearsal to the saved version and current evidence. In `WatchesPage.svelte`,
  disable approval while dirty and invalidate a stale preview. Show the actual source
  and destination for each operation. Keep run results separate from the pending queue.
  Journal changes, report partial completion and expose Undo only for real changes.

**Blocking tests** in `eval/tests/test_wave3_act_safety.py` must replace a file at the
same path before both Act and Ask later, then again between validation and move. Include
a dismissed parent, global Off, simultaneous approvals, Stop midway and a crash after a
move. Verify file contents, journal, visible report and Undo after reopening the app.

### 1C. Connected-app permission boundary

- [x] In `integrations/mcp.py` and `mcp_sensor.py`, deny unattended use by default. The
  ordinary wrapper marks tools as unknown/external and today's exclusion list admits
  arbitrary operations. Require independently established read scope under ADR-0065.
  Show a reason when a tool only works interactively. Never infer safety from its name,
  hints or successful execution. Keep the normal policy, tool enablement and audit checks.
- [x] Replace grant-then-activate with one reviewed operation in `app.py`, the service
  and store. Show service, destination, account, fixed arguments, cadence, data leaving
  the device and delivery choice. Bind approval to the automation, access revision,
  connector identity, credential generation, operation, schema and canonical arguments.
  A failed activation leaves no permission. Deleting a watch revokes its grant.
- [ ] In `services/mcp_service.py`, invalidate on sign-out, account or credential changes,
  disabling a tool and permission or schema changes. Serialize revocation with dispatch.
  Cancel pending calls and discard late results. Explain that an already sent request
  cannot be recalled. Reject background prompts, tool chaining and silent SDK replays.

**Blocking tests** must use a loopback MCP server through the actual wrapper. Include a
write tool advertised as a read, altered arguments, changed schema during dispatch, two
watches with identical arguments, revoked credentials, failed approval and deletion.
Assert request counts, no orphan grants and no late evidence, notice or action.

## 2. Make time and delivery reliable

- [x] Split the reminder due queue from blocking filesystem, network and model work in
  `watch_service.py`. Use bounded workers, per-source timeouts and isolated errors.
  Do not stretch timers on battery. Expose the real polling floor and power adjustment
  for each source. MCP currently defaults to 15 minutes with a 5-minute floor. Web pages
  default to an hour with a 15-minute floor. Neither promises instant delivery.
- [x] In `schedule_sensor.py`, anchor new intervals and relative delays to activation.
  Persist the next due instant, use elapsed time while awake and retain local calendar
  intent. Preview time zone and next occurrences. Ask again for expired absolute dates.
  For a missing local time use the first valid instant, for a repeated time fire once.
  Recalculate on zone change. Cover late first checks, restart and sleep across a due time.
- [ ] In `gate.py` and the store, separate due, recorded, presented and read. Atomically
  record a unique occurrence, progress and pending delivery. Restore snoozes on schedule
  without opening Inbox. Coalesce missed repeats. Preserve one final delivery for a
  completed one-shot while rejecting stale, paused, deleted or superseded occurrences.
- [x] Inbox only must stay silent, including reminders. Only an explicitly urgent reminder
  may bypass quiet hours. Respect busy, focus, fullscreen and Stop on replay. Persist the
  ordinary one-hour cooldown and three-interrupt daily budget across restart. Charge once
  on presentation acknowledgment. Keep the reminder exceptions in ADR-0060.
- [x] Replace the single overwritten notice with a recoverable queue. Group quiet-hour
  catch-up, deduplicate replay across windows and reconnects and paginate beyond 50 items.
  Show why an item waited. Keep history separate from active capacity and bound retention.

**Acceptance** with a fake clock and blocked MCP transport covers approval at 10:00:59,
first one-minute due at 10:01:59, no early delivery and at most one scheduler tick of
awake delay on AC or battery when eligible. Include a closed UI, duplicate events,
quiet-hour release, snooze, a burst of 60 items and restart between record and display.

## 3. One definition across chat, Settings, Summon and task reports

- [ ] Add built-in source descriptors alongside `services/sensors/`. Each source compiles,
  validates, checks grounding and describes its definition. Expose `watches.sources`
  and `watches.preview` through the existing RPC boundary. Preview, proposal and edits
  perform no DNS lookup, request, model call, database write or live source test.
  Label any separate live check with its destination and require the necessary consent.
- [ ] Give `propose_watch` flat typed fields for schedule, source, filter, response and
  delivery. Keep polling pace separate from repetition. Return `code`, `field`, `hint`
  and `ask_user` for invalid input. Allow one safe format repair. Missing intent goes to
  the user. Validate every field against its source, including path, numeric scope,
  urgency and destination after outside text. Avoid language-specific intent shortcuts.
- [ ] Return a code-generated summary, next due, last result, effective status, delivery
  and limits from list and preview. Omit raw predicates, private arguments and steps.
  List before changing, qualify ambiguous matches and support a proposed patch by stable
  ID. Show a before/after card with Keep existing and Apply change. Keep the original
  running until approval and an atomic swap. Never delete first to emulate replacement.
- [x] In `watchDraft.ts` and storage, preserve cursor and Act approval for a rename.
  Separate display, timing, detection and permission changes. Reset only affected state.
  Reapprove changed scope and rehearse changed actions. Normalize legacy folder globs
  and reject ignored predicates. Preserve compatible old definitions on round trip.
- [ ] Route `ControlHud`, `TaskReport` and `SkillsPage` through the same preview. Never
  guess 30 minutes, store a sensitive selection as a title or put a raw chat ID in a
  reminder. Clarify unclear dates. Offer only valid routine inputs and real SPA event
  publishers. Exclude self-generated events that could trigger loops.
- [ ] In the native Summon path, check the same foreground window and current exclusions
  before and after selection capture, including a switch within one process. Keep the
  time bound, private-window and password guards. Explain unavailable selections without
  a clipboard fallback. Test a late result, changed focus and a long selection whose
  time expression would otherwise be truncated.

**Acceptance** compares compiled definitions across surfaces, including English and
Arabic, invalid dates, conflicting fields, rename, canceled replacement, repeated submit,
partial model output and hostile source content. Extend existing Node and Python tests
and run the same offline tool-call cases on both candidate local model families.

### Contract to test across surfaces

| Request | Core response or effect |
| --- | --- |
| `watches.sources` | Supported source kinds, fields, units, capabilities, limits and reasons for disabled choices from cached discovery. |
| `watches.preview` | Canonical meaning, effect of global limits, next occurrences, changed scope and required review, or field errors. |
| `list_watches` | Concise, paginated matches with a safe identifying reference, current status, scope and cadence. |
| `propose_watch` or proposed change | A durable review item linked to the relevant definition version. No new action runs yet. |
| Approve or confirm removal | Revalidate and apply once. Return the actual resulting state or a conflict with the current definition. |
| `proactive.open` | A linked chat ID and successful activation, or a reason the item remains unread. |

## 4. Fix Automations and companion layouts at every supported size

Geometry fixes can land alongside step 1. Connect the guided form after step 3.

### 4A. Right-click menu and character centering

The four screenshots from 2026-12-12 are regression cases for this work. The menu is
positioned inside the clipped character stage. The previews center a 64 × 72 canvas
whose 48 × 48 character starts at (0, 24). This leaves 16 extra pixels on the right
and 24 above at 1×. At 4× the character's horizontal center is 32 pixels left of the
canvas center.

- [x] **Right-click menu.** Move `CharacterMenu.svelte` out of the sprite stage in
  `CompanionWindow.svelte`. Open a compact panel beside the character with a visible
  gap. Measure its content, reserve the space and flip sides near a monitor edge.
  Use the available space above or below if neither side fits. Keep the character
  stationary and fully visible, including its bed and props. Preserve the chat or HUD
  state and restore the original window bounds when the menu closes.
- [x] Give the menu a compact status and model header, consistent row spacing, one
  centered icon column and aligned labels. Separate Quit SPA and keep the entire last
  row and bottom border visible. Scroll inside the panel only when the monitor work area
  requires it. Support keyboard navigation, Escape, outside click and a second right-click.
- [x] **Appearance → Walk.** In `AppearancePage.svelte`, center the character body
  horizontally within the preview and give its feet breathing room above the lower
  border. Preserve the floor baseline, walk motion and clear space for the state badge.
- [x] **Appearance → Sleep.** Center the whole bed and sleeper as one scene. Keep both
  posts, the canopy, feet and sleep effects inside the frame with balanced side margins.
  Use one stable anchor per animation so the scene never jitters between frames.
- [x] **What's New.** In `WhatsNewModal.svelte`, center the small waving character on
  both axes within its gold frame. Leave room for the whole wave, hat and feet. Use a
  shared portrait layout in `Sprite.svelte` that accounts for transparent padding.
  Check preset thumbnails, the Settings mascot, opacity preview, welcome and chat avatar
  for the same offset. Preserve integer pixel scaling and the desktop sprite's existing
  prop space, pointer hit area and drag anchor.

**Visual acceptance** captures Walk, Sleep, the What's New wave and the full right-click
menu before and after. Check Idle, Think, Done and reactions as well. Compare the intended
artwork center to the frame center within one rendered sprite pixel across the animation.
Verify zero intersection between menu and artwork at 2× and 3×, including all monitor
corners, mixed DPI, busy state, active watches and a long model name. Open and dismiss
repeatedly without movement, clipping, lost clicks or an invisible window blocking input.

### 4B. Approve an automation directly in chat

- [x] As soon as the core saves a proposal requested in the active chat, open a compact
  approval pop-up in that chat. Reuse `WatchProposalCard.svelte` with the same proposal ID
  and version as Inbox. Associate it with the originating conversation and turn in
  `client.svelte.ts`. Trigger only from a confirmed proposal, never from assistant text
  or an unrelated `inbox.changed` event. No navigation to Inbox is required.
- [ ] Show the name, exact trigger, next run, intended action and delivery choice.
  For changes show the old and new values. Show any connected account, destination
  and required read permission before consent. Explain any global limit that prevents
  the automation from running.
- [x] **Approve** applies the reviewed proposal once. **Decline** discards only that
  proposal and leaves any existing automation unchanged. **Later**, Escape and close
  leave it pending, with Review available in the original chat and Inbox. Restore focus
  to the conversation. Never preselect approval or let Enter from the composer approve.
- [ ] Keep the result visible in chat. Confirm the actual state and next run after
  success, or explain a hold or error and offer recovery. Synchronize decisions across
  chat, Settings and Inbox. Queue multiple proposals one at a time behind any active
  approval. If the user switches chats or hides SPA, keep the review in its original
  conversation without taking focus or reopening it repeatedly.

**Acceptance** asks for a repeating reminder in chat. Approve it without leaving chat
and verify exactly one active reminder and no pending badge. Repeat with Decline,
Later, an existing automation replacement, a failed save, a decision from another
window and two rapid proposals. No duplicate, accidental or stale approval may run.

### 4C. Automation list, form, notifications and HUD

- [x] In `WatchesPage.svelte`, lead with New automation, global mode and quiet hours.
  Explain Off and show pending proposals and Ask later under Needs review. Keep running,
  paused, held and completed rows distinct. Show the reason and a recovery action for
  each hold. Never show a live toggle on a proposal. Keep grants and reflexes inspectable.
- [x] Center the switch, icon and actions within the summary row. Scope grid styles to
  direct list children. Place Edit, Routine and Review in one mutually exclusive drawer
  spanning the full row. Wrap actions below the summary when space runs out. In the
  960-pixel test window the nested routine panel was only 232 pixels wide and left
  55 pixels for the destination field. Test the actual container width.
- [x] Guide creation and editing through **What to watch → How to respond → Review**.
  Offer schedule examples, allowed folder and event pickers, public HTTPS pages, supported
  SPA events and connected-app fields generated from schemas. Reserve JSON for Advanced.
  Show only compatible filters and clear fields and consent when the source changes.
  Span lone fields, align checkboxes to the first line, wrap the footer, link inline
  errors to fields and show why Save is unavailable even when the name is empty.
- [ ] Share the review card between Inbox, chat and Settings. Preserve the actual choice
  of delivery on approval. Distinguish Later from Decline. Show exact effect and arguments
  with secrets masked. Keep internal IDs and concurrency tokens out of visible approvals.
  Count pending actions separately from unread notices and deduplicate the combined badge
  in chat, character and HUD. Keep Inbox reachable at zero.
- [x] In `CompanionWindow.svelte`, reuse the shortcut notice's reserved side space for
  `NoticeBubble`. The current 3× card began 20 pixels left and 15 pixels above the stage.
  Measure content, pick the available side, preserve the character anchor and restore
  the window on dismissal. Clamp speech, point tails toward the head, allow the tall HUD
  body to scroll and keep headers and primary actions reachable.

**Acceptance** uses 480, 620 and 760 pixel containers plus narrow and wide Settings
windows. Check 2× and 3× sprites, both sides, monitor edges, multiple DPI settings,
drag, sleep, long labels, keyboard focus, Escape, status announcements and reduced
motion. Verify bounds, no coverage of the character, tail alignment within four pixels,
no focus theft and no unreachable controls. Repeat in native Tauri on Windows.

## 5. Read important events and invite a conversation

- [ ] After 1C, handle startup discovery, paginated catalogs, tool-list updates, reconnect,
  protocol errors and bounded backoff. Distinguish connecting from revoked access.
  Preserve structured-only results through the real MCP adapter. Bound bytes, elements,
  pages and time. Permit only reviewed continuation semantics. Mark incomplete coverage
  and avoid advancing past unseen items. Never treat a failed check as an empty source.
- [ ] Map stable item and thread IDs, sender, subject, priority, label and direct mention
  only where supplied. Let users choose supported conditions, including match-any terms.
  Establish a silent baseline. Detect new matches and transitions to important, deduplicate
  reordered or repeated results and group a burst by thread. Expose weaker text-change
  detection honestly. For folders, distinguish inaccessible from empty, preserve overflow
  beyond a batch and avoid dropping a burst as noise.
- [ ] Minimize passive RPC and event payloads in `watch_service.py`. Send one source label,
  match reason and permitted preview. Keep bodies, raw evidence and summaries out of
  passive events, logs and badges. Limit evidence lifetime and fetch details on explicit
  Open. In `ProactiveInbox.svelte`, show the requested local summary in its own section.
- [x] Let an opted-in rule initiate a short question when the user is free. For example,
  “A new message mentions you in Project updates. Want a summary?” Use the approved
  rule and safe metadata. Offer Discuss, Snooze, Dismiss and Pause. Never promote an
  email's own urgency claim into an interruption exception.
- [ ] In `agent/proactive.py`, `storage/chats.py`, the client and both Open handlers,
  reserve the intended chat before marking anything read. If busy, stay in the current
  chat and keep the item unread. Open the same linked conversation on retry. Present a
  source card and relevant starter actions instead of JSON. Mark the chat's origin,
  shield outside text and require a user turn for any foreground follow-up. Do not
  silently transfer private evidence to a cloud model or send a response.

**Acceptance** uses a synthetic mailbox and a message feed with different field names.
An existing ordinary item becomes important, a new mention arrives, pages overlap and
the connection drops. Expect one invitation per eligible change, a reason for each
suppressed bubble, no lost unread items, one linked chat per event and no automatic
reply or model wake. Include malicious message text, a busy chat and revocation mid-read.

## 6. Add real scheduled tasks after the earlier gates pass

- [ ] Keep reminders, fixed routines and model tasks distinct. In the last case, review
  a concrete objective, approved input set, frequency, output, cost and explicit local
  wake permission. Offer a sample run on demand with no file creation. Old notes stay
  notes. Never upgrade a reminder or grant automatically.
- [ ] Use `runtime/lifecycle.py` and the existing arbiter for cancellable P1 work. Isolate
  it from interactive context, profile, skills and permissions. Check the Act ceiling and
  scope before reading, waking, generating and publishing. Default to deferral on battery
  and during manual sleep. Foreground work preempts warm-up and inference.
- [ ] Proposed pilot limits for measurement are one concurrent job, at most one run per
  automation per hour, one generation, 4,096 input tokens, 512 output tokens and 120
  seconds total per run. Clamp to available context, report truncation and defer excess
  work. These limits apply only to analysis. Show them before approval.
- [ ] Persist a claim per occurrence. On interruption, reconcile the journal before any
  retry. Write only a new file under a preapproved template, with Undo. A collision keeps
  the result in Inbox and leaves the original file intact. Surface missed runs, failures
  and partial work. Additional actions wait for separate foreground approval.

**Acceptance** runs a weekday digest over approved local documents. Test cold and warm
starts, unavailable model, battery, sleep, foreground preemption, timeout, hostile input,
revoked folder, filename collision, crash during save and Stop. Assert no double write,
interactive history, cloud fallback or authority outside the approved inputs and output.

## Rollout and evidence

1. Capture each failing case before fixing it. Ship 1A–1C as independently testable
   corrections. Keep unverifiable reads and unsafe actions held with an explanation.
2. Land reminder reliability and layout corrections independently. Add the shared
   authoring contract before migrating any callers. Verify old databases against copies
   in temporary folders. Preserve IDs, compatible approvals, pending items and Undo.
3. Gate invitations on delivery recovery and verified reads. Gate scheduled analysis on
   ADR acceptance, blocking safety tests and measured resource use. Withdraw each new
   capability independently on failure. Keep definitions readable and suspend unsupported
   work. Never restore a revoked grant or rerun a completed occurrence during rollback.
4. Run offline pytest and evaluation gates, Ruff, Pyright, Node form tests, Svelte checks,
   companion build and native visual checks. Track duplicate/missed occurrences, delivery
   delay, tool selection and repair rates, local wake cost and foreground latency on the
   supported hardware tiers. Keep measurements local. Update the user guide and release
   notes with tested behavior, limits and recovery steps.

The initial review baseline had 206 focused Python tests. See the implementation
checkpoint for the subsequent verification and remaining release work.
