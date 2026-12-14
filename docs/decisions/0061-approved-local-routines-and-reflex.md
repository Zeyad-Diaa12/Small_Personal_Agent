# ADR-0061: Approved local routines, and a reflex path for proven skills

- **Status:** Accepted
- **Date:** 2026-12-10 (Accepted 2026-12-11 after Wave 3 blocking safety evals passed)
- **Deciders:** maintainer
- **Related:** [ADR-0032](0032-skills.md), [ADR-0045](0045-undo-and-task-report.md),
  [ADR-0048](0048-skill-drafting-and-patching.md), [ADR-0057](0057-unrequested-copy-and-initiator.md),
  [ADR-0060](0060-proactive-watches-and-inbox.md)

## Context

ADR-0060 stops at Suggest: a watch can propose, the user starts. The roadmap's last proactivity
level, **Act**, lets SPA do a routine on its own; and its Reflex path handles simple, repeated
commands with code before the model is called. Both are only safe if what runs was approved by
the user, is bounded, stays on this computer and can be undone.

## Options considered

### Option A — let the model act at the Act level with the watch firewall
- Pros: no new parts.
- Cons: the model improvises with nobody watching; the firewall refuses most useful actions.

### Option B — routines: fixed, approved, rehearsed steps
A routine is a short list of tool calls with variables, drafted from a task that worked or from
a repeated pattern, and saved only when the user approves it after a dry run.
- Pros: what runs is exactly what the user saw; bounded and undoable.
- Cons: less flexible than the model.

## Decision

Option B, in two parts.

1. **Approved local routines (the Act level).**
   - A routine is drafted as an ADR-0048 skill draft: Markdown in `skills/_drafts/`, never
     active until the user approves it (ADR-0032: only the user adds skills).
   - A candidate is offered only after the same tool on the same normalized target was used at
     least three times on at least two different days.
   - **Bounded:** local tools only (files in the allowed folders, apps on this computer); no
     sending, uploading, paying, running code or deleting without the Recycle Bin. At most a
     fixed number of steps and one run per trigger.
   - **Mandatory dry-run rehearsal** before approval: every step is checked by the policy and
     shown to the user with what it would change, without changing anything. A step that would
     ask or be refused makes the routine unapprovable.
   - **At run time** every step still goes through the policy, as initiator `watch` (ADR-0060),
     every file change is recorded for Undo task (ADR-0045), and a task report is written.
2. **Reflex compiler.** A skill with a proven record (ADR-0048 quality stats, approved by the
   user) whose steps need no judgment can be compiled into a reflex: code matches the command
   and runs the steps without calling the model, falling back to the model on any mismatch or
   failure. The user can turn any reflex off.

## Consequences

- Act never means "the model does whatever it decides" while the user is away.
- Routines are only as good as their dry run; a changed folder or app makes one fail safely and
  say so in the inbox.
- Accepted on 2026-12-11 after all blocking safety cases in `eval/tests/test_wave3_act_safety.py`
  passed (busy deferral, mid-routine Stop, partial-write Undo, stale revision/hash rejection,
  destination collision and cross-volume rejection, and Ask-later injection guards).
- **Revisit** if users want routines that send or upload, which would need a new ADR.

**Note (2026-12-11, ADR-0064):** Routines are stored as versioned structured step lists with typed
evidence slots in `watches.db`, strictly separated from Markdown skills (ADR-0032, ADR-0048) so a
model-drafted skill can never become executable code without an explicit user **Save as routine**
action and dry-run rehearsal bound to `(revision, dry_run_hash)`.
