# ADR-0048: Quarantined skill drafting, targeted patching, and rollback

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** project owner
- **Related:** amends [ADR-0032](0032-skills.md) (skills remain user-approved; adds quarantined
  drafts and history), [ADR-0012](0012-permission-approval-policy.md) (approvals),
  [ADR-0047](0047-post-task-reflection-and-memory-evolution.md) (reflection)

## Context

ADR-0032 gives SPA portable Agent Skills (`SKILL.md` folders) that only the user may create,
edit, import, or turn on. That rule protects SPA against persistent prompt injection, but it
also means users have to author and maintain every skill by hand even after SPA successfully
figures out a multi-step workflow or recovers from a flaw in an existing skill.

The project owner decided (2026-12-06):
- **Activation:** auto-drafted skills and skill patches are **always quarantined** in
  `skills/_drafts/` until the user explicitly approves them (preserving ADR-0032's core rule).
- **Scripts:** auto-drafted skills are **Markdown-only** (`SKILL.md`); only the user manually
  adds runnable scripts (`.py`, `.ps1`, `.js`).

## Options considered

### Who activates drafted skills and patches
- **A. Always quarantine in `skills/_drafts/` until the user clicks Approve (chosen).** Keeps
  ADR-0032's trust boundary unbroken: no page or model output can install or alter a standing
  instruction on its own.
- **B. Auto-activate untainted drafts with Undo.** Riskier because a standing skill affects
  every future chat.

### Runnable scripts in auto-drafted skills
- **A. Markdown-only (`SKILL.md`) for auto-drafted skills (chosen).** Small models write clearer
  checklists than scripts and never generate unreviewed executable code.
- **B. Allow drafting scripts too.** Adds code-generation safety and maintenance risk.

## Decision

1. **Quarantined draft staging (`skills/_drafts/`).**
   - `SkillStore.list()` and `SkillStore.get()` ignore folders starting with `_` or `.` (already
     enforced by `NAME`), so `skills/_drafts/` and `skills/_history/` are completely invisible to
     `SkillBook.catalog()`, `use_skill`, and `read_skill_file`.
   - At most 5 pending drafts are kept in `skills/_drafts/`; unreviewed drafts older than 14 days
     are automatically pruned when new drafts arrive.
   - Each draft stores a JSON envelope (`id`, `kind`: `"new"` | `"patch"`, `name`, `description`,
     `reason`, `text`, `diff`, `tainted`, `created`, `source_task_id`) so the companion can show
     the full preview or unified diff and an explicit warning badge whenever `tainted=True`.
2. **Deterministic static skill validator (`agent/learning/distiller.py`).**
   - Before a draft or patch is staged, code validates:
     - valid `SKILL.md` front matter (`name` and `description`) and no name collision for new
       drafts;
     - length ≤ 6,000 characters for auto-drafted skills (concise for small models);
     - zero secret patterns (`check_text` / secret regex);
     - `<skill>` / `</skill>` tag shielding (`shield()`);
     - **Markdown-only:** drafts may never include or create `.py`, `.ps1`, or `.js` files;
     - **Tool-name check:** flags any unknown tool names referenced in backticks against the
       active tool registry.
3. **Targeted skill patching and 1-click rollback (`skills/_history/`).**
   - When a task used an existing skill and hit an error it later recovered from, the reflector
     may propose `patch_existing` with a targeted replacement (`target` + `replacement`) or an
     appended `## Edge cases and fixes` note rather than rewriting the whole file.
   - Approving a patch copies the previous `SKILL.md` to
     `skills/_history/<name>/<timestamp>.md` before writing the updated file, allowing 1-click
     rollback via `learning.revert_skill`.
4. **Manual "Save as skill" trigger.**
   - Users can also trigger skill drafting on demand for a completed task (`learning.save_task_as_skill`),
     going through the exact same static validator and `_drafts/` approval preview.
5. **Local per-skill quality stats (`storage/memory/skill_stats.py`).**
   - `memory.db` tracks `(skill_name, uses, successes, failures, last_used, last_error)` locally
     so Settings → Skills can flag skills that repeatedly fail and guide patching.
6. **Promotion is user-only (preserves ADR-0032).**
   - Approving a draft calls `SkillService` (`learning.approve_draft`) from the user's RPC action,
     writes `skill_draft_approved` to `audit.jsonl`, moves the skill into `skills/<name>/SKILL.md`
     (enabling it if requested), and removes the draft. No agent tool can approve drafts or write
     to `skills/`.

## Consequences

- SPA can turn recurring multi-step workflows into reusable skills and propose minimal fixes when
  a skill breaks, without ever weakening ADR-0032's security boundary.
- Every skill edit from a patch keeps a local snapshot in `skills/_history/` for instant undo.
- Users stay in full control through Companion review cards and Settings → Skills.
