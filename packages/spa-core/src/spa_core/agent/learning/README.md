# `spa_core.agent.learning`

Post-task self-improvement loop for SPA (ADR-0047, ADR-0048):

- `trace.py` — compact, secret-masked `TaskTrace` builder (<= 2,500 chars).
- `gate.py` — deterministic 0-token trigger deciding whether a completed task warrants reflection.
- `reflector.py` — single bounded small-model distillation call with strict Python JSON validation.
- `distiller.py` — Markdown-only `SKILL.md` drafting, targeted patching with diffs, and static validation.
- `coordinator.py` — preemptable background worker applying the taint firewall and quarantine rules.
