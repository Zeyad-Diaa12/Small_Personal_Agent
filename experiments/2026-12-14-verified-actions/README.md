# Can SPA verify synthetic action choices offline?

- **Date** 2026-12-14
- **Status** Done for single decisions
- **Owner** SPA research
- **Related** [Q-002](../../docs/decisions/open-questions.md), [ADR-0019](../../docs/decisions/0019-training-methodology.md)

## Hypothesis

Production parsers can reject incorrect action labels in original synthetic fixtures before a
model is involved. A wrong-role control resolving, an ambiguous label being accepted, or a
different answer after changing the temporary path would invalidate this pilot.

## Setup

Windows x64, i7-13700HX, 32 GB RAM, Python 3.12.12, workspace lockfile, local SPA working
tree based on 1e80b12 with uncommitted harness changes. Seed 20261214. CPU only. No model,
teacher output, user data, network, browser process, desktop interaction or screenshots.
Run from the repository root with the workspace dependencies already cached.

```powershell
uv run --offline python experiments/2026-12-14-verified-actions/generate.py
uv run --offline ruff check experiments/2026-12-14-verified-actions
uv run --offline pyright experiments/2026-12-14-verified-actions/generate.py
```

## Data card and results

Version 1 uses original deterministic templates under the repository license. Six field
names, two values per name, randomized control order and reference numbers. Each run writes
one JSONL file to a new system temporary directory. The temporary input files are removed.
Each row has a goal, surface, observation, target call, and a short record of the check.
Only the goal, surface and observation belong in input. Exclude the target and check.
The file paths contain a portable `$ROOT` placeholder. Recreate the fixtures and bind it
before execution. Never execute arbitrary generated calls against the host.

| Surface | Cases | Evidence |
| --- | ---: | --- |
| File tool | 12 | Read both temporary files, checked the requested contents and rejected a decoy. |
| Browser | 24 | The production form resolver found 12 unique fields and refused 12 ambiguous labels. |
| Desktop | 24 | The production window resolver found 12 unique edits and refused 12 ambiguous labels. |

All 60 target argument objects passed schema validation using SPA's tool schemas or the
desktop fill property subset. Each UI case also rejected a same-name button reference and
an absent number. Two runs produced identical bytes with SHA-256
`06e7f3d2b1bf84eca15edcfb42099301d7fee68fee664858da14bc74436c6938`.

## Conclusion and limits

These are generator smoke tests. An ambiguous result checks that the name failed to resolve.
The choice to ask and the wording are authored, not proven optimal. The file check exercises
the read function in isolation. UI checks use synthetic accessibility objects and stop before
typing. No policy integration, real rendering, model accuracy, visual grounding, successful
submission or training gain was measured. The small, repetitive set would reward memorization.
Keep these templates out of any reported benchmark and out of training.

Next, execute varied model-selected actions in isolated applications. Grade the resulting
state independently, include recovery paths, and hold out entire task and layout families.
