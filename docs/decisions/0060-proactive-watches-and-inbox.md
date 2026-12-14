# ADR-0060: Proactive watches and an inbox, with a firewall for watch runs

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** maintainer
- **Related:** [ADR-0012](0012-permission-approval-policy.md), [ADR-0018](0018-memory-design.md),
  [ADR-0041](0041-fewer-approvals.md), [ADR-0051](0051-per-tool-approval-overrides.md),
  [ADR-0055](0055-unseen-addresses.md), [ADR-0057](0057-unrequested-copy-and-initiator.md),
  [ADR-0058](0058-model-standby-and-inference-arbiter.md),
  [ADR-0061](0061-approved-local-routines-and-reflex.md)
- **Amends:** ADR-0012 (a rule no override can open), ADR-0018 (a second local database),
  ADR-0051 ("Never ask" does not reach watch runs), ADR-0055 (watch runs never send)

## Context

Phase 7 asks whether SPA can notice things for the user without screenshots in the background
and without draining the battery. Proactive assistants fail in two ways: they nag, and they act
when nobody is watching. A small local model that wakes every minute to "check" would also cost
the resources ADR-0058 just saved.

## Options considered

### Option A — the model polls on a timer
- Pros: flexible.
- Cons: wakes the model all day; every check is a chance for injected text to act.

### Option B — two tiers: deterministic checks first, the model only for what changed
Code checks cheaply (a time, a folder, a page's fingerprint, an MCP or SPA event). Only a real
change can produce an inbox item, and only the user's chosen level decides what happens next.
- Pros: zero model calls while nothing changes; a clear place for the firewall.
- Cons: each kind of watch needs its own check code.

### Option C — no proactivity
- Pros: nothing new to secure.
- Cons: Phase 7 is not answered.

## Decision

Option B.

1. **Watches** (`storage/watches.py`, `watches.db` in SPA's data folder, SQLite WAL): kinds
   `time`, `folder`, `page`, `mcp` and `spa`; each has a target, a predicate, an interval, a
   level and a status (`active`, `paused`, or `proposed` until the user accepts one SPA
   suggested). Check progress (cursor, last fingerprint) is kept per watch. Only the user
   creates, changes or deletes a watch.
2. **Two tiers.** Tier 1 is deterministic code: it costs no tokens and never calls the model.
   Tier 2 runs only when tier 1 found a change, at P1 under the arbiter (ADR-0058).
3. **Levels**, global (`proactivity_level`, default `off`) and per watch, never above the
   global one: **Off**; **Notice** (an inbox item, nothing else); **Suggest** (an item with a
   suggested action the user can start with one click); **Act** only for approved local
   routines (ADR-0061).
4. **Proactive Inbox.** Items carry the watch, its revision, evidence (what changed, as data),
   a source label and the suggested action. Status: unread, read, snoozed, dismissed, opened.
5. **Anti-nagging contract.** Quiet hours (`quiet_hours_enabled`, 22:00–08:00 by default)
   hold notices; one item per watch revision and change; identical items are merged; a
   dismissed kind of item backs off; nothing interrupts a running task; the character shows a
   small notice, never a pop-up over the user's work.
6. **Digests** are written warm only (when the model is already loaded, never waking it from
   standby) and with **zero tools**: they summarize the evidence already collected and cannot
   act. What a watch saw reaches the model inside `<watch_event>`, made inert by `shield()`.
7. **The firewall: `limit_watch_runs`.** A task a watch started (initiator `watch`,
   ADR-0057) runs under a policy rule placed right after the hard denies and **before** the
   user's per-tool overrides (ADR-0051) and Auto mode, so neither can open it:
   - **Allowed:** read-only tools, and new files in the allowed folders (nothing replaced).
   - **Refused:** deleting or overwriting, running code, payments, uploads, sending text off
     the computer, the clipboard, driving app windows and changing memory.
   - **Everything else asks**, including reading a web page (it sends its address off the
     computer). A question waits in the inbox; nothing is approved while nobody is there.
   - An unknown initiator counts as a watch.
   - Read-only calls still pass the later rules, such as the taint and address checks.

## Consequences

- With proactivity off (the default) nothing runs and nothing is stored.
- No watch can reach the user's accounts, files or the web beyond what the user approves at the
  moment, whatever was set to "Never ask".
- Watches for pages need care for site terms and rate limits; their check interval has a floor.
- **Follow-up:** `decide()` must receive the initiator from the running task (ADR-0057);
  until it does, the firewall is in the policy but no watch run reaches it.
- **Revisit** if users turn proactivity off because of noise (the contract failed), or if tier
  1 checks cost measurable battery.

**Note (2026-12-11, Wave 2 proactivity amendments):**
- **Generic revocable MCP read grants:** Carved out of §7 for watch polling only (never for watch
  Act runs). A user may grant a specific connected non-CUA MCP tool background polling access,
  bound to `(server_identity, tool_name, schema_hash, canonical_arguments_hash)` with fixed
  arguments only (no evidence placeholders). An MCP `readOnlyHint` or ADR-0051 "Never ask"
  override never confers this grant. Creation shows the destination, tool, and fixed arguments;
  every polled call is audit-logged; changing the server identity, tool schema, or arguments
  invalidates the grant; and Settings lists every active grant with a one-click Revoke button.
- **`propose_watch` chat tool:** Built-in chat tool that creates watches strictly as `proposed`
  (never `active`). In a tainted chat, the target and filters must appear in the user's own
  words (reusing ADR-0057) or the proposal is refused; activation always requires user approval.
- **Reminder lane:** `time` watches (including one-shot "check back" reminders) bypass cooldown
  and the daily interrupt budget and stay pending to re-deliver once the user is free, while
  still respecting quiet hours unless explicitly marked `urgent`.
- **Display minimization for MCP/email notices:** Companion bubbles and HUD previews show only
  source label, sender/title, and item count (no message body); full evidence is shown only on
  Open.
- **Explicit warm-only digest (§6):** Model-written prose digests run only on an explicit user
  **Summarize** click in the inbox, warm-only, with zero tools, and abortable on foreground work.
- **Quiet-hours bundle and local metrics:** Notices held during quiet hours release as one
  grouped inbox card when quiet hours end. Local-only retention counters (opens, dismissals,
  snoozes per watch) stay in `watches.db` and never leave the device.

**Note (2026-12-11, Wave 3 / ADR-0064):** §7 is amended so an approved, rehearsed Act routine
bound to `(revision, dry_run_hash)` may perform same-volume, no-overwrite file moves and renames
between explicitly approved allowed folders (with full ADR-0045 Undo journaling and immediate halt
on collision or path change), and so non-hard-gate `ask` steps may park in the frozen-argument
**Ask later** inbox queue (never covering payments, deletes, or code execution).

**Note (2026-12-12, changing existing watches):**
- **`list_watches` and `remove_watch` chat tools:** SPA could propose a watch but could not see or
  remove one, so it could not replace a reminder when asked. `list_watches` is read-only.
  `remove_watch` is destructive: it asks every time, in Manual and Auto mode, and the card names
  the watch and what it does. A name that fits several watches is refused with the choices; a
  watch that changed after the card was shown is not removed. So §1 still holds: the user decides
  every removal, and a watch run can use neither `propose_watch` nor `remove_watch` (§7).
- **Editing:** Settings edits any watch in place, active ones included. Only the changed fields
  are sent. A new target or filter starts a fresh baseline. Rename, pause and resume preserve
  compatible Act approvals. Changing executable scope requires a new rehearsal. Changing a
  connected read requires a fresh review and atomic replacement of its grant (ADR-0065).
- **Reminder timing and delivery** follow [ADR-0065](0065-automation-authoring-and-scheduled-tasks.md).
  Delays and intervals start at activation. Timers use their due time even on battery.
  Inbox only stays silent. The companion confirms presentation separately from reading.
  Resolved notices older than 90 days can be pruned on startup, except those retained for
  an open approval, routine history or Undo.
