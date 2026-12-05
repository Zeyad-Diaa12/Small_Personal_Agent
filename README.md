# SPA — Small Personal Agent

> A lightweight, local-first, autonomous personal AI agent powered by a specialized
> Small Language Model — with a small animated companion living on your desktop.

SPA understands natural-language instructions, reasons about tasks, and acts: through
computer use, tool calling, external integrations, and the Model Context Protocol (MCP).
Its desktop companion shows what the agent is *actually* doing — thinking, planning,
using tools, waiting for your approval, celebrating a finished task.

**Goals:** accessible on modest hardware · private by default · user in control ·
extensible through tools and MCP · expressive and pleasant to work with.

## Status

A Windows developer preview includes the Python agent core, llama.cpp inference, the Tauri
companion and MCP tools. The [ADRs](docs/decisions/) record the architecture. Evaluation continues
for the [final base model](docs/decisions/open-questions.md), with Qwen 3.5 and Gemma 4 available
as working models. See the [Windows quick start](docs/windows-quick-start.md) if you received a preview installer.

## Download

Every preview is on the [Releases page](../../releases): the Windows installer, its SHA-256
checksum, the quick start and the third-party notices. Previews are not signed yet, so Windows
SmartScreen warns before the first run.

## Repository map

| Path | What's there |
|------|--------------|
| [docs/vision.md](docs/vision.md) | The full project brief: vision, capabilities, companion, privacy, research goals |
| [docs/roadmap.md](docs/roadmap.md) | Phased plan, framed as questions to investigate |
| [docs/capability-map.md](docs/capability-map.md) | Conceptual areas of the system (not an architecture) |
| [docs/decisions/](docs/decisions/) | Architecture Decision Records + open-questions register |
| [docs/research/](docs/research/) | Literature notes, surveys, comparisons |
| [experiments/](experiments/) | Self-contained, reproducible experiments |
| [packages/](packages/) | Python core (`spa-core`) and model interface (`spa-model`) |
| [eval/](eval/) | Evaluation harness `spa-eval`; datasets in [eval/datasets/](eval/datasets/) |
| [companion/](companion/) | Tauri and Svelte desktop companion, pixel-art assets and their generator |
| [AGENTS.md](AGENTS.md) | Rules for contributors and AI coding agents |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |

## Development

Requires [uv](https://docs.astral.sh/uv/). From the repository root:

```powershell
uv sync
uv run pre-commit install
uv run pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [eval/README.md](eval/README.md).

## License

Code and documentation are licensed under the [Apache License 2.0](LICENSE)
([ADR-0002](docs/decisions/0002-license-apache-2.md)). Licenses for future model weights and
datasets will be decided separately.
