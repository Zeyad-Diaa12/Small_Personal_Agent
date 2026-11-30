# Contributing to SPA

Thanks for your interest! SPA is in an early, research-driven phase, so the most valuable
contributions right now are **research notes, experiments, and well-argued decision proposals**.

Before anything else, read [AGENTS.md](AGENTS.md) — it holds the project rules for humans and
AI agents alike — and skim [docs/vision.md](docs/vision.md).

## Ways to contribute

- **Research:** add a note in [docs/research/](docs/research/) (survey a model family,
  inference runtime, benchmark, computer-use technique, overlay technology, …).
- **Experiments:** copy [experiments/_template/](experiments/_template/) and answer one
  concrete question with a reproducible setup.
- **Decisions:** propose an ADR in [docs/decisions/](docs/decisions/) for an item in the
  [open-questions register](docs/decisions/open-questions.md).
- **Design:** ideas for the desktop companion's character, states and interaction.

## Workflow

1. Branch from `main`: `feat/…`, `fix/…`, `docs/…`, `exp/…`, `adr/NNNN-…`.
2. Keep changes small and focused; update docs in the same change.
3. Use [Conventional Commits](https://www.conventionalcommits.org/) (see AGENTS.md §4).
4. Open a pull request using the template; link related ADRs / open questions.
5. Sign off every commit (`git commit -s`) to certify the
   [Developer Certificate of Origin](https://developercertificate.org/). Contributions are
   licensed under [Apache-2.0](LICENSE).
6. Never commit secrets, personal data, model weights, datasets, or large binaries.

## Principles your contribution must respect

Local-first, no telemetry by default, user approval for sensitive actions, full traceability,
least privilege for tools, companion visuals driven by real agent events, and resource
efficiency. Details in [AGENTS.md §3](AGENTS.md).
