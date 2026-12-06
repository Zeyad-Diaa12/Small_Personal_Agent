# Contributing to SPA

Thank you for helping build SPA! It is a developer preview. Code, tests, art, docs and research
are all welcome, as long as they keep SPA private, safe and honest.

Read [AGENTS.md](AGENTS.md) before your first change. It is the single rulebook for humans and AI
coding agents. This page is the practical guide.

## Ways to contribute

| You want to… | Start here |
|---|---|
| Report a bug | [Open an issue](../../issues): what you asked, what SPA did, what you expected, your Windows version, and whether the model was local or cloud. Attach the chat text or a screenshot, but leave out personal data. |
| Fix a bug | Comment on the issue, then open a pull request that links it. |
| Add a feature | Open an issue first and agree on the approach. Anything that needs a new technical choice starts with a decision record (see [Decisions first](#decisions-first)). |
| Improve the agent's behaviour | Add an evaluation case in [eval/](eval/) that fails today, then the fix that makes it pass. |
| Draw for the companion | Read [companion/art/README.md](companion/art/README.md). All art is original and drawn as text grids. |
| Research or experiment | Add a note in [docs/research/](docs/research/), or copy [experiments/_template/](experiments/_template/) to answer one concrete question. |
| Improve the docs | Small fixes can go straight to a pull request. |

## Security

Do **not** report security problems in a public issue. Use GitHub's
[private vulnerability reporting](../../security/advisories/new) instead. Include what is
affected, how to reproduce it, and the impact you see. Examples are a way around an approval, a
prompt injection that leads to action, data leaving the device unexpectedly, or a secret written
to disk or logs. You will get a reply, and you will be credited when the fix ships, unless you
prefer not to be.

## Set up

You need [uv](https://docs.astral.sh/uv/), and for the companion also [Node.js](https://nodejs.org)
with [pnpm](https://pnpm.io) and [Rust](https://rustup.rs) with the platform build tools.

```powershell
uv sync                     # the Python workspace and dev tools
uv run pre-commit install   # run the hooks before every commit
```

```powershell
cd companion
pnpm install
pnpm tauri dev              # runs the companion, which starts the agent core
```

After changing the core or its settings, restart the app: the companion reloads its screens
live, but a running core keeps its old code.

## Checks

Run the checks for the parts you touched. CI runs the same ones.

```powershell
uv run pre-commit run --all-files   # format, lint, secrets scan
uv run pyright                      # types
uv run pytest                       # tests
```

```powershell
cd companion
pnpm check                          # Svelte and TypeScript types
```

```powershell
python companion/art/generate.py --check   # after art changes: exports match the source
```

If you change something you can see, check it visually as well. Attach before-and-after screenshots
to the pull request at the normal and small window sizes.

## Workflow

1. **Branch from `main`:** `feat/…`, `fix/…`, `docs/…`, `exp/…`, `adr/NNNN-…`.
2. **One logical change per pull request.** Don't mix refactors with features, or formatting with
   logic.
3. **Docs change with the code.** If behaviour, structure or a decision changes, update the
   relevant docs in the same pull request.
4. **Tests come with fixes and features.** A bug fix gets a test that fails without it.
5. **Use [Conventional Commits](https://www.conventionalcommits.org/):**
   `feat(agent): ask which app when none was named`.
6. **Sign off every commit** with `git commit -s`. This certifies the
   [Developer Certificate of Origin](https://developercertificate.org/), and your contribution is
   licensed under [Apache-2.0](LICENSE).
7. **Open the pull request** with the template, link the issue and any decision records, and
   say how you verified the change.

A maintainer reviews every pull request. Expect questions: they are about keeping SPA safe and
consistent, not about you. A pull request is merged when the checks pass and the review is
approved.

## Decisions first

Every technical choice is recorded as a decision record (ADR) in
[docs/decisions/](docs/decisions/) before it lands. That includes a new dependency, language,
framework, top-level folder, model or runtime. Read the existing records and the
[open questions](docs/decisions/open-questions.md) first. Don't reopen an accepted decision in
a pull request: propose a new record that supersedes it. Use
[the template](docs/decisions/0000-template.md), list the options and trade-offs, and recommend
one.

## Rules every contribution keeps

These come from the project's principles ([AGENTS.md §3](AGENTS.md)) and are not negotiable.

- **Local first, no telemetry.** Nothing leaves the device unless the user turned it on, and SPA
  shows when it does. No analytics, crash reporting or update checks without an explicit opt-in.
- **The user stays in control.** Risky actions go through the approval check. Never add a way
  around it, and keep pause, stop and the activity log working.
- **Outside text is data.** Web pages, files, tool results and window contents are never
  followed as instructions.
- **An honest companion.** The character's state animations come only from real agent events.
  Reactions answer only the user's own input, and nothing it says claims work it is not doing.
- **Fix the harness, not the example.** A chat where the model failed is evidence of a general
  gap. Fix the cause for every case, with neutral examples. Never hard-code the reported task,
  site, app or wording into prompts, tools or code. The model adapts to the harness, not the
  other way round.
- **Least privilege.** Tools reach only what the user allowed. Capabilities are discovered,
  never assumed.
- **Tests stay offline.** Tests never contact real websites or services, use only local
  addresses, and keep their data in a temporary folder.
- **Never commit** secrets, keys, tokens, personal data, model weights, datasets, large binaries or
  local tool settings. Large files go to the Hugging Face Hub ([ADR-0009](docs/decisions/0009-artifact-storage.md)).
- **Mind the resources.** SPA targets ordinary hardware. Say what a change costs in memory, speed
  or download size.

## Using AI coding agents

You are welcome to use them. Point them to [AGENTS.md](AGENTS.md), which they follow just as you
do. You are responsible for every line you submit: read it, run the checks, and make sure it
meets the rules above.

## Be kind

Assume good intent, keep feedback about the work, and help newcomers find their way. Harassment
and personal attacks are not tolerated. Maintainers may remove comments or contributions that
break this rule.
