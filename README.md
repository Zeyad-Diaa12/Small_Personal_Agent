<div align="center">

<img src="companion/src-tauri/icons/128x128@2x.png" alt="SPA's companion: a small pixel-art character in a cream hoodie" width="160" />

# SPA · Small Personal Agent

**A private AI agent that lives on your desktop, works with your files, apps and the web,
and always asks before anything risky.**

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-1f2a44)](LICENSE)
[![Platform: Windows preview](https://img.shields.io/badge/platform-Windows%20preview-e3a832)](docs/windows-quick-start.md)
[![Status: developer preview](https://img.shields.io/badge/status-developer%20preview-f4ecd8)](docs/roadmap.md)
[![Contributions welcome](https://img.shields.io/badge/contributions-welcome-3f7a4a)](CONTRIBUTING.md)

[Download](#download) · [What it does](#what-spa-does) · [Getting started](#getting-started) ·
[Contributing](#contributing) · [Roadmap](docs/roadmap.md)

</div>

---

<p align="center">
  <img src="docs/media/spa-tour.jpg" alt="Nine stills from SPA's launch video: the companion lands on the desktop, sorts files, uses a calculator, researches the web, connects to a calendar MCP server, runs a skill, asks before deleting files, and shows off its outfits and beds" width="900" />
</p>

## What is SPA?

SPA is an open-source personal AI agent that runs on your own computer. You talk to it in plain
language. It works out what to do and does it, with the tools you allow, and shows you every step.

A small pixel-art companion sits on your desktop and is the face of the agent. It thinks when SPA
thinks, picks up a wrench when SPA uses a tool, and raises a card when SPA needs your approval.
When nothing is happening, it wanders off to bed. Its animations come only from what the agent is
really doing, so a glance at the character tells you the truth.

## Objectives

SPA sets out to prove that a useful agent does not need a data centre, a subscription or your
data.

- **Local first.** The model runs on your computer by default. Nothing leaves the device unless you
  turn it on, and SPA always shows when something does.
- **You stay in charge.** Risky actions wait for your approval. You can pause, stop or undo, and a
  global shortcut stops the agent at any time.
- **Open and inspectable.** Every action is logged in a form you can read. Every technical choice is
  written down and argued in a public [decision record](docs/decisions/).
- **Small models, strong harness.** SPA gets the most out of small language models through
  careful context, safe tools and clear limits. It does not rely on one model's quirks.
- **Runs on ordinary hardware.** SPA targets everyday laptops and measures memory, speed and energy.
- **Pleasant to live with.** A companion with personality that you can customise, not a black box.

## What SPA does

| | |
|---|---|
| 💬 **Chat and reason** | Ask questions, draft text, plan tasks. Long chats are summarised so nothing important is lost. |
| 📁 **Work with your files** | Read, sort, rename and organise files in the folders you allow. |
| 🌐 **Research the web** | Search and read several pages at once, then answer with the sources named. |
| 🖥️ **Use your apps** | Read windows as text, then click and type in them, when you turn it on. |
| 🧭 **Browse for you** | Open sites, read them and fill in forms in its own separate browser profile. |
| 🔌 **Connect tools** | Add tools through the [Model Context Protocol](https://modelcontextprotocol.io), on your computer or remote. |
| 🧩 **Learn skills** | Add instructions SPA can follow for your recurring tasks. Only you add or change them. |
| 🧠 **Remember what matters** | Keeps a short "About you" profile, default apps for kinds of tasks, and notes you ask it to keep. You can see, edit and clear all of it. |
| 🧾 **Handle long tasks** | Works through bigger jobs step by step, keeps track of what is done, and stops the moment you say so. |
| 🙋 **Ask when unsure** | When a request is vague, SPA asks one short question instead of guessing. |

### Safety by design

- **Approval cards** show exactly what SPA wants to do, and where data would go, before it happens.
- **Manual or Auto mode.** Auto lets routine work run freely, but SPA still asks before paying,
  deleting or running programs. It also asks before sending your data out after reading text
  written by others.
- **Allowed folders, tools and sites** are chosen by you. Capabilities are never assumed.
- **Prompt-injection aware.** Web pages, files and tool results are treated as data, never as
  instructions.
- **No telemetry.** SPA does not phone home. Secrets are kept in an encrypted store, never in
  settings files or logs.
- **Activity log and a stop key** (<kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd>).

### The companion

- Shows the agent's real state: listening, thinking, planning, using a tool, waiting for you,
  recovering from an error, done.
- Reacts to you: click, pat, drag it around, or double-click to chat.
- Goes to sleep in its own bed after a while, and wakes when you need it.
- Yours to style: 8 hairstyles, 4 outfits, 15 accessories, eyes, skin tone and any colour you
  like, plus its size and opacity.
- Even its bed: 7 bed styles, 6 quilt patterns, 4 decorations and 3 night effects, all in your
  colours.

## How it works

```mermaid
flowchart LR
    U([You]) -- chat, approvals --> C[Desktop companion<br/>character · chat · settings]
    C <-- local, token-protected connection --> A[Agent core<br/>plans · checks permissions · logs]
    A --> M[(Language model<br/>on your computer by default)]
    A --> T[Tools<br/>files · web · apps · browser · MCP · skills]
    A --> S[(Local storage<br/>chats · memory · audit log)]
```

The **agent core** runs the loop: understand, plan, act, check the result, report. Every tool call
passes one permission check and lands in the audit log. The **companion** is a separate desktop
app. It draws the character, the chat and the settings, and shows only events the core really
sent. The [architecture overview](docs/architecture.md) and the
[decision records](docs/decisions/) go deeper.

## Download

Previews are published on the [**Releases page**](../../releases). Each one includes the Windows
installer, its SHA-256 checksum, a quick start guide and the third-party notices.

> **Note:** SPA is a developer preview. The installers are not signed yet, so Windows SmartScreen
> warns before the first run. Check the checksum. If your organisation blocks unsigned apps, wait
> for a signed build.

| Platform | Status |
|---|---|
| Windows 11 (64-bit) | Developer preview |
| macOS | Planned |
| Linux | Planned |

## Getting started

1. **Install** the preview and launch **SPA Preview** from the Start menu. The character appears on
   your desktop.
2. **Follow the welcome.** Tell SPA what to call you (optional), pick a model to run on your
   computer, and approve its download. You can also point SPA to a model file you already have,
   or connect a cloud model if you prefer.
3. **Choose how often SPA asks:** Manual asks before anything risky; Auto handles routine work.
4. **Double-click the character** and ask for something, like *"Sort the PDFs in my Documents into
   folders by year."*
5. **Turn on more** in **Settings** when you are ready: app windows, the browser, MCP servers,
   skills and default apps.

The [Windows quick start](docs/windows-quick-start.md) covers requirements, every setup step,
uninstalling and troubleshooting.

### Build from source

You need [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) with
[pnpm](https://pnpm.io), and [Rust](https://rustup.rs) with the platform build tools.

```powershell
git clone https://github.com/Zeyad-Diaa12/Small_Personal_Agent.git
cd Small_Personal_Agent
uv sync
cd companion
pnpm install
pnpm tauri dev
```

The companion starts the agent core for you. Details are in [companion/README.md](companion/README.md)
and [packages/](packages/).

## Repository map

| Path | What is there |
|---|---|
| [packages/](packages/) | The agent core and the model interface |
| [companion/](companion/) | The desktop companion, its pixel art and the art generator |
| [eval/](eval/) | The evaluation harness and datasets |
| [experiments/](experiments/) | Self-contained, reproducible experiments |
| [docs/](docs/) | [Vision](docs/vision.md), [roadmap](docs/roadmap.md), [architecture](docs/architecture.md), [decisions](docs/decisions/), [research](docs/research/) |
| [AGENTS.md](AGENTS.md) | Rules for contributors and AI coding agents |

## Contributing

Contributions of every size are welcome: bug reports, fixes, features, tests, research notes,
pixel art, docs and translations. Start with [**CONTRIBUTING.md**](CONTRIBUTING.md). It explains
how to set up, the checks to run, and the few rules that keep SPA private, safe and honest.

- 🐛 **Found a bug?** [Open an issue](../../issues) with what you asked, what happened and what you
  expected.
- 💡 **Have an idea?** Open an issue first, so we can agree on the approach before you build it.
- 🔒 **Found a security problem?** Please report it privately, as described in
  [CONTRIBUTING.md](CONTRIBUTING.md#security), not in a public issue.

## The logo

The logo is SPA's companion itself: an original 48×48 pixel-art character, drawn for this project.
It has messy brown hair with a cowlick, a friendly smile, and a cream hoodie with a small robot
emblem on the chest.

- **What it stands for:** a helper that is small, approachable and always visible. It is not a
  faceless assistant.
- **Colours:** navy `#1f2a44`, cream `#f4ecd8` and gold `#e3a832`, the same palette as the app.
- **Use it** crisp and at whole-number sizes (×2, ×3, ×4), never smoothed or stretched, with
  space around it.
- **Source:** the art is generated from text grids in [companion/art/](companion/art/), and the app
  icons are in [companion/src-tauri/icons/](companion/src-tauri/icons/). It is covered by the
  project's license.

## License

SPA's code and documentation are released under the [Apache License 2.0](LICENSE). Licences for
any future model weights and datasets will be decided and documented separately. Third-party
components keep their own licences, listed with each release.

<div align="center">
<sub>Made in the open, one small step at a time. If SPA helps you, a ⭐ helps others find it.</sub>
</div>
