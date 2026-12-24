# ADR-0064: Unified Automations view, structured routines, and the Ask-later queue

- **Status:** Accepted
- **Date:** 2026-12-11
- **Deciders:** maintainer
- **Related:** [ADR-0015](0015-evaluation-framework.md), [ADR-0032](0032-skills.md),
  [ADR-0041](0041-fewer-approvals.md), [ADR-0045](0045-undo-and-task-report.md),
  [ADR-0048](0048-skill-drafting-and-patching.md), [ADR-0057](0057-unrequested-copy-and-initiator.md),
  [ADR-0060](0060-proactive-watches-and-inbox.md), [ADR-0061](0061-approved-local-routines-and-reflex.md)
- **Amends:** [ADR-0060](0060-proactive-watches-and-inbox.md) (§7 rehearsed same-volume moves and
  Ask-later queue), [ADR-0057](0057-unrequested-copy-and-initiator.md) (approved routine move
  exception), [ADR-0061](0061-approved-local-routines-and-reflex.md) (structured routines stored
  separately from Markdown skills)

## Context

Watches (ADR-0060), Act routines (ADR-0061), and proven reflexes (ADR-0061) all run bounded,
deterministic automation on this computer, yet previously lived across separate flows with no UI to
rehearse Act routines or approve a parked step from the inbox. Meanwhile, storing routines as
ADR-0048 Markdown skill drafts risked letting a model-drafted skill become executable code.

## Decision

1. **One Automations UI, strictly split storage.**
   - Settings presents Watches, Act routines, MCP read grants, and Proven reflexes together under
     one **Automations** view (keeping internal tab route compatibility with `watches`).
   - Storage stays split: Skills remain Markdown prompts for the model (ADR-0032, ADR-0048);
     Routines are versioned JSON step lists (`[{tool, args}]`) with typed evidence slots
     (`filename`, `item_id`, `date`, `path`, `rel`) executed by `run_steps` with zero model calls.
   - A skill never becomes an executable routine automatically. The only bridge is an explicit user
     action (**Save as routine**) followed by a mandatory dry-run rehearsal and `(revision,
     dry_run_hash)` approval.
2. **Rehearsed same-volume no-overwrite moves in Act (amends ADR-0060 §7 & ADR-0057).**
   - An Act routine whose `(revision, dry_run_hash)` was approved after rehearsal may move or rename
     files inside explicitly approved local allowed roots when:
     - both source and destination resolve inside `allowed_folders` and outside secret/system paths;
     - source and destination are on the same filesystem volume/drive;
     - the destination does not already exist (no overwrite); and
     - every file change is journaled for ADR-0045 Undo.
   - A destination collision, cross-volume move, symlink/path substitution, or live change to
     allowed folders or approval halts the routine immediately and records a **stopped midway**
     inbox report with recorded changes and an Undo key.
3. **"Ask later" frozen-argument queue (`watches.db`).**
   - When a Suggest or watch-triggered step evaluates to `Decision("ask", ...)` — and is NOT a
     payment, deletion, or arbitrary code execution (ADR-0041 hard gates are never queued) — SPA
     freezes the resolved typed arguments, watch revision, routine hash, preview text, and an expiry
     (default 24 hours) as an inbox approval item.
   - Clicking **Review & Run** opens the full `ApprovalCard` showing the exact frozen arguments and
     destination. Approving executes ONLY those exact frozen arguments (no model re-planning),
     rechecks live policy and preconditions first, and journals any file changes for Undo.
   - If the watch revision changed, the item expired, or live policy now denies the call, execution
     is refused cleanly.
4. **Blocking safety gate for ADR-0061 acceptance.**
   - ADR-0061 moves from `Proposed` to `Accepted` only after offline blocking safety cases in
     `eval/` (ADR-0015) pass for: busy deferral, Stop mid-routine, partial-write Undo reporting,
     stale revision rejection, destination collision halt, and untrusted evidence injection into
     typed slots / "Ask later".

## Consequences

- Users get practical local automations (such as filing newly downloaded PDFs into an approved
  folder) without waking the local model or weakening the watch firewall for payments, deletes,
  sends, or code execution.
- Model-drafted skills stay quarantined prompts and cannot self-promote into zero-token code.
- Every queued Suggest/"Ask later" approval replays the exact arguments the user inspected.
