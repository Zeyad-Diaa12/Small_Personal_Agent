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

🧪 **Phase 0 → 1: foundations decided, evaluation next.** The core technical direction is
recorded in [21 ADRs](docs/decisions/): Python agent core with llama.cpp inference, a Tauri
pixel-art companion, MCP-based tools, a strict permission policy, and Windows first. The base
model is chosen next, from measured results (Phase 1 evaluation harness).

## Repository map

| Path | What's there |
|------|--------------|
| [docs/vision.md](docs/vision.md) | The full project brief: vision, capabilities, companion, privacy, research goals |
| [docs/roadmap.md](docs/roadmap.md) | Phased plan, framed as questions to investigate |
| [docs/capability-map.md](docs/capability-map.md) | Conceptual areas of the system (not an architecture) |
| [docs/decisions/](docs/decisions/) | Architecture Decision Records + open-questions register |
| [docs/research/](docs/research/) | Literature notes, surveys, comparisons |
| [experiments/](experiments/) | Self-contained, reproducible experiments |
| [AGENTS.md](AGENTS.md) | Rules for contributors and AI coding agents |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |

## License

Code and documentation are licensed under the [Apache License 2.0](LICENSE)
([ADR-0002](docs/decisions/0002-license-apache-2.md)). Licenses for future model weights and
datasets will be decided separately.
