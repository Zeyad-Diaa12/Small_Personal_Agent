# ADR-0080: A folder for the release build

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** amends [ADR-0008](0008-monorepo.md) (areas of the repository);
  [ADR-0020](0020-packaging-distribution.md) (installer); [ADR-0052](0052-in-app-updates.md) (updates)

## Context

The Windows installer of every release is built by scripts in `experiments/2026-12-03-windows-installer/`. That folder is for throwaway work
([AGENTS.md](../../AGENTS.md), section 2). The scripts are the product's release build: CI calls them, and the update feed depends on what
they make. Someone who cleans up old experiments would break the next release.

## Options considered

### Option A: leave them where they are
- Pros: no change to a release pipeline that works.
- Cons: the folder says one thing and is another. New contributors look for the build in the wrong place.

### Option B: `companion/packaging/`
- Pros: no new top-level folder.
- Cons: the installer also holds the Python core, the browser parts and the llama.cpp programs. It is not part of the companion.

### Option C: `packaging/windows/` (chosen)
- Pros: easy to find, and macOS and Linux get a place beside it later (ADR-0005).
- Cons: one more top-level folder.

## Decision

1. The scripts and notices for the Windows release build move to `packaging/windows/`, with their history. `packaging/` has a README that says what
   belongs there.
2. The move is one commit that changes no behaviour: only paths in the scripts, the release workflow, CI and the documents that name them.
3. The experiment's folder stays with its README. It says what was learned and where the build lives now.
4. Accepted ADRs, plans and research notes that name the old path are not rewritten. The experiment's README is enough.

## Consequences

- The release build is where people look for it.
- The first release after the move proves the path in the release workflow. Before that, the build and the smoke test run once locally.
- **Revisit when** a second operating system gets an installer.
