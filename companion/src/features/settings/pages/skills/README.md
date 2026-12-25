# companion/src/features/settings/pages/skills/

Parts of the Skills settings page (`../SkillsPage.svelte`, ADR-0032, ADR-0048, ADR-0079).

| File | What it owns |
|------|--------------|
| `skillsLogic.ts` | Pure helpers for trust/listing status, changed-since checks, plain-text control/bidi sanitization, file sorting, search/filtering, history filtering, and folder paths |
| `skillsLogic.test.ts` | Node unit tests for `skillsLogic.ts` |
| `SkillCheckView.svelte` | "Check and trust" view showing one exact `skills.get` / `skills.import` snapshot as plain text, with scripts listed first and digest-bound trust button |
| `SkillRow.svelte` | Compact 1–2 line skill row with expandable details, metadata, unknown tools, trust actions, and routine proposal form |
| `SkillEditor.svelte` | `SKILL.md` editor with front-matter help including a `metadata.triggers` example |
| `SkillDrafts.svelte` | Quarantined skill drafts awaiting user approval |
