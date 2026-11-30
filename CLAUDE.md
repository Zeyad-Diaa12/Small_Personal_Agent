# CLAUDE.md

All project rules live in **AGENTS.md** — read and follow it. It is imported here so there is
a single source of truth:

@AGENTS.md

## Claude Code–specific notes

- Before any technical proposal, read `docs/decisions/` (ADRs) and
  `docs/decisions/open-questions.md`.
- When a task would make a technical commitment without an ADR, stop and draft the ADR
  (use `docs/decisions/0000-template.md`) instead of picking silently.
- Keep personal/machine-specific settings in `.claude/settings.local.json` (git-ignored).
  Shared project settings, if ever needed, go in `.claude/settings.json`.
- Use Conventional Commits (see AGENTS.md §4). Only commit when asked.
