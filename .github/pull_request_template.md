## What & why

<!-- One logical change. What does it do and why is it needed? Link the issue it closes. -->

## Type

- [ ] Fix
- [ ] Feature
- [ ] Evaluation case or test
- [ ] Companion art or UI
- [ ] ADR (decision proposal)
- [ ] Research note or experiment
- [ ] Docs / chore

## How I verified it

<!-- Commands you ran and what they showed. For visible changes, screenshots before and after. -->

## Links

<!-- Issues, related ADRs, open questions (Q-xxx), experiments -->

## Checklist

- [ ] Follows [AGENTS.md](../AGENTS.md) and [CONTRIBUTING.md](../CONTRIBUTING.md); no technical commitment without an accepted ADR
- [ ] Fixes the cause for every case; nothing from a reported chat (task, site, app, wording) is hard-coded
- [ ] Approvals, the activity log and the stop key still cover everything this change can do
- [ ] Docs updated in this same change
- [ ] Tests added or updated; they stay offline
- [ ] Checks pass locally (pre-commit, pyright, pytest; `pnpm check` and the art check when touched)
- [ ] No secrets, personal data, weights, datasets, or large binaries
- [ ] Conventional Commit messages, every commit signed off (`git commit -s`)
