# ADR-0045: Undo a task's file changes, and a report of what changed

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** project owner
- **Related:** [ADR-0012](0012-permission-approval-policy.md) (risks, audit log),
  [ADR-0013](0013-agent-event-contract.md) (events), [ADR-0018](0018-memory-design.md)
  (local SQLite), [ADR-0027](0027-approval-modes.md) and [ADR-0041](0041-fewer-approvals.md)
  (deleting always asks), [ADR-0036](0036-about-you-and-saved-facts.md) (Undo for memory),
  [roadmap Phase 5](../roadmap.md), [positioning](../research/positioning.md)

## Context

SPA's positioning promises execution the user can check and undo (vision, "Positioning").
Today it does not keep that promise for files:

- `delete_file` erases a file permanently.
- `write_file` can overwrite a file, and `copy_file` and `move_file` can replace one, with no
  copy of the old version kept.
- Moves, renames, new files and new folders are in the audit log, but nothing can reverse them.
- After a task, the user learns what changed only from the model's answer, and the model can
  leave things out or get them wrong.

Deleting and overwriting already ask for approval in both modes (AGENTS.md §3, ADR-0041). That
stays. Approval prevents a mistake when the user reads the card carefully; undo repairs one when
they did not, or when a whole task went the wrong way.

On 2026-12-06 a probe on this project's Windows 11 machine sent a scratch file to the Recycle
Bin through `shell32.SHFileOperationW` (with `FOF_ALLOWUNDO`, about 0.2 s), found its record
(`$I…`) in the user's `$Recycle.Bin` folder by its original path, and restored it by moving the
matching `$R…` file back. Only ctypes and the Windows API were used.

## Options considered

### Where deleted and overwritten files go
- **A. The Windows Recycle Bin (chosen).**
  - Users know it and can restore files by hand, even without SPA.
  - Windows manages the space it takes.
  - Drives without a Recycle Bin, such as many USB sticks and network drives, can't use it.
- **B. SPA's own undo folder.**
  - Simple to restore, and it works on every drive.
  - SPA must cap its size and expire copies.
  - The files are hidden from the user outside SPA.

### What Undo reverses
- **A. The whole task (chosen).** One button reverses every file change of the task.
- **B. The whole task or single changes.** More control, but more buttons, and later changes
  can depend on earlier ones (a file created and then moved).

### How long a task stays undoable
- **A. As long as the chat exists (chosen).** The list of changes is kept with the chat.
- **B. Seven days.** Less to keep, but problems noticed later can't be undone.

### When the task report appears
- **A. Only after a task that changed files (chosen).** Plain questions get no report.
- **B. After every task.** Consistent, but adds noise.

## Decision

1. **Deleted and overwritten files go to the Recycle Bin.**
   - `delete_file` sends the file to the Recycle Bin instead of erasing it.
   - Before `write_file`, `copy_file` or `move_file` replaces an existing file, the old file
     goes to the Recycle Bin first.
   - SPA uses `SHFileOperationW` through ctypes, so there is no new dependency.
   - **Windows must never quietly erase instead.** Before deleting, SPA checks that the file's
     drive has a Recycle Bin. After deleting, it checks that the file's record is in the bin.
     Where either check fails (no bin on the drive, or a file too big for it), the change is
     permanent: the approval card says so before the user agrees, and the report lists it as
     not undoable.
2. **SPA records every change its own file tools make.**
   - Each record holds:
     - the task and chat it belongs to;
     - the kind of change: created, moved or renamed, deleted, or overwritten;
     - the paths involved;
     - the Recycle Bin record, if there is one;
     - a fingerprint (size and modification time) of what SPA left behind.
   - The records live in SPA's local SQLite data and are deleted with the chat (ADR-0018).
   - Like the audit log, they hold file paths and never leave the device.
   - Only SPA's built-in file tools are recorded. Changes made by commands, skill scripts,
     MCP tools, apps (computer use) or the browser are not, because SPA cannot see them.
3. **Undo reverses the whole task, newest change first.**
   - **How each kind of change is reversed:**
     - a file SPA created goes to the Recycle Bin;
     - a folder SPA created is removed only if it is empty;
     - a moved file is moved back if its old path is free;
     - a deleted or overwritten file is restored from the Recycle Bin. Any version SPA wrote in
       its place goes to the Recycle Bin first, so undo never erases anything.
   - **Later edits are never overwritten.** If a file no longer matches the fingerprint SPA
     recorded (the user or another program changed it), that step is skipped and the result
     names it.
   - A file emptied from the Recycle Bin is reported as gone.
   - **Undo is the user's own action.** It needs no approval card. It is written to the audit
     log and sends events like any task (ADR-0013). It is not offered while a task runs in that
     chat.
   - A task stays undoable as long as its chat exists.
4. **A task report after every task that changed files.**
   - **Code writes it from the records and the audit log, not the model.** It appears as a
     short card under the answer and lists:
     - what changed;
     - what can be undone;
     - what SPA could not track, such as commands that ran, actions in apps or the browser,
       and messages sent.
   - It ends with **Undo task**, or says why nothing can be undone.
   - It appears only when the task changed files through SPA's tools. Actions SPA cannot
     track are listed in it then, but they don't make a report of their own, so using an app
     or browsing ends with the answer alone. Plain questions and read-only tasks get none.
   - **The model learns of an undo.** A short note is added to the end of the chat's history,
     saying which changes were reversed and which were left, so the next request in that chat
     doesn't rely on paths that changed back.
5. **Approvals don't change.** Deleting and overwriting still ask in Manual and Auto mode.
   The card now says where the file goes: "goes to the Recycle Bin" or "can't be undone: this
   drive has no Recycle Bin".
6. **Tests stay offline and off the user's Recycle Bin.**
   - Tests use a fake recycler.
   - One Windows-only test recycles and restores its own file in a temporary folder.
   - A blocking test checks that Undo never overwrites a file changed after SPA's change.

## Consequences

- "Check and undo" becomes true for files, the most common kind of change SPA makes. It also
  gives Phase 6's panel ("what can be undone") something real to show.
- Deleted files still take disk space until Windows or the user empties the Recycle Bin.
- Changes made through commands, apps, the browser and MCP tools stay undoable only by hand.
  The report says so plainly instead of hiding it.
- macOS and Linux will need their own trash (ADR-0005). The record format does not depend on
  Windows.
- **Revisit triggers:**
  - the Recycle Bin record format or API changes;
  - users want single-change undo;
  - commands or MCP tools start to declare their file changes in a form SPA can record.
