# ADR-0010: GitHub Actions CI, pyright type checking, pre-commit hooks

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-019, [ADR-0005](0005-os-targets.md) (OS order), [ADR-0006](0006-languages-and-python-tooling.md) (Python tooling), [ADR-0008](0008-monorepo.md) (path-aware CI)

## Context

ADR-0006 chose uv, ruff and pytest but left the CI service and type checker open. The code is
on GitHub. The project should catch problems as early as possible without slowing down a solo
developer.

## Options considered

- **CI:** GitHub Actions (built in, free for public repositories; private repositories get
  2,000 minutes a month, with Windows runners counting double) vs. external CI services (no
  benefit here).
- **Type checker:** mypy (most established, slower), pyright (fast, strict, same engine as VS
  Code's Pylance), ty (very fast, same vendor as uv/ruff, but newer).
- **Local checks:** pre-commit hooks vs. relying on CI only.

## Decision

1. **GitHub Actions** is the CI service. CI is added together with the first package
   (ADR-0006). On every pull request and push to `main` it runs, for the areas that changed:
   - `ruff check` and `ruff format --check`
   - `pyright`
   - `pytest`

   Tests run on **Windows** plus at least one other OS, on **Python 3.12 and the latest stable
   Python**. CI must pass before merging into `main`.
2. **pyright in `standard` mode** is the type checker, configured in `pyproject.toml`.
   Stricter settings may be applied per package. Switching to ty requires an ADR.
3. **pre-commit hooks** run locally before each commit:
   - ruff (lint with auto-fix, and format)
   - basic hygiene: trailing whitespace, final newline, valid YAML/TOML/JSON, merge-conflict
     markers, large files (block anything above ~1 MB, in line with ADR-0009)
   - secret scanning (e.g. gitleaks)

   Hooks are installed with `pre-commit install` (documented in CONTRIBUTING.md once the config
   exists). Contributors never skip hooks (AGENTS.md §6).
4. CI also runs the pre-commit hooks, so skipping them locally is caught.

## Consequences

- Same checks locally and in CI. VS Code shows the same type errors as CI.
- Windows CI uses minutes faster while the repository is private. Mitigated by path-aware jobs
  and by running the full OS matrix only on `main` if needed.
- Revisit triggers: ty becomes stable and clearly better, or CI cost or time becomes a burden.

**Note (2026-12-01, ADR-0025):** CI also checks the companion. A `companion` job on
`windows-latest` runs:

- `pnpm install --frozen-lockfile`
- `pnpm check` (svelte-check)
- `vite build`, which must come first because Tauri's `generate_context!` needs `dist/`
- `cargo fmt --check` and `cargo clippy -- -D warnings`

The job runs when `companion/**` changes.

**Note (2026-12-02):** the lint job also runs `python companion/art/generate.py --check`, which
fails when a committed sprite sheet differs from what the art generator draws.

**Note (2026-12-04, ADR-0020):** a second workflow, `release.yml`, builds and smoke-tests the
Windows installer on tags, by hand, and on pull requests that change the installer build. It
needs no secrets and publishes nothing; its output is a build artifact.

**Note (2026-12-06): fewer Actions minutes.** The private repository used 90% of its 2,000
monthly minutes in early December. A CI run cost about 39 billed minutes, 30 of them on
Windows. Each PR paid that on every push, and once more after the merge. So, as the
consequences above allowed:

- A first `changes` job reads `git diff` against the PR's base, or against the previous `main`.
  Python tests run only when `packages/`, `eval/`, `pyproject.toml` or `uv.lock` changed. The
  companion job runs only when `companion/` changed. Lint and pyright always run on Ubuntu.
- pytest runs on Ubuntu with Python 3.12 and the latest Python. On pull requests it also runs
  on Windows with Python 3.12, the Python the installer ships. The decision above still holds
  across the set: Windows plus another OS, Python 3.12 plus the latest.
- The Windows jobs run only on pull requests. A push to `main` gets lint and the Ubuntu tests,
  since its change was already tested in its PR.
- `release.yml` no longer runs on pull requests. A change to the installer build is checked
  by running it by hand on its branch (`gh workflow run release.yml --ref <branch>`).
- Every job has a timeout, so a stuck run can't use up minutes.

A Python-only PR push now costs about 21 billed minutes instead of 39, and the merge about 9
instead of 39. If the repository becomes public, standard runners cost no minutes and this
note can be revisited.
