<div align="center">

<img src="companion/src-tauri/icons/128x128@2x.png" alt="SPA's companion: a small pixel-art character in a cream hoodie" width="140" />

# SPA · Small Personal Agent

**A private, open-source AI agent that lives on your desktop.**<br />
It works with your files, apps and the web, runs on your own computer, and always asks before
anything risky.

[![CI](https://github.com/Zeyad-Diaa12/Small_Personal_Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Zeyad-Diaa12/Small_Personal_Agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/release-v0.4.4--preview-e3a832)](../../releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-1f2a44)](LICENSE)
[![Platform: Windows 11](https://img.shields.io/badge/platform-Windows%2011-0078d4)](docs/windows-quick-start.md)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab)](pyproject.toml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-3f7a4a)](CONTRIBUTING.md)

[**Download**](#-download) · [**Features**](#-features) · [**Quick start**](#-quick-start) ·
[**Architecture**](#-architecture) · [**Roadmap**](#-roadmap) · [**Contributing**](#-contributing) ·
[**Security**](#-security)

</div>

<div align="center">
<img src="docs/media/spa-demo.gif" alt="Animated tour of SPA: your computer just got a roommate. It sorts files, uses apps with its own pointer, browses, researches the web, connects tools, learns skills, remembers you, handles long tasks, checks its work, undoes a whole task, keeps watch and comes when called. Auto mode still asks before deleting, paying or running code. It runs on your PC with no telemetry, and you can style the character and its bed." width="960" />
</div>

## Overview

SPA is a personal AI agent that runs on your own computer. You ask in plain language; SPA works
out the steps, carries them out with the tools you allow, and shows you every action it takes.

A small pixel-art companion sits on your desktop and is the face of the agent. It thinks when SPA
thinks, picks up a wrench when SPA uses a tool, and raises a card when SPA needs your approval.
When nothing is happening, it wanders off to bed. **Every animation comes from what the agent is
really doing**, so a glance at the character tells you the truth.

### Why SPA?

| | |
|---|---|
| 🔒 **Local first** | The model runs on your computer by default. Nothing leaves the device unless you turn it on, and SPA always shows when something does. |
| 🙋 **You stay in charge** | Risky actions wait for your approval. Pause, stop or undo at any time, with a global stop key. |
| 🔍 **Open and inspectable** | Every action lands in an activity log you can read. Every technical choice is argued in a public [decision record](docs/decisions/). |
| 🧠 **Small models, strong harness** | Careful context, safe tools and clear limits get the most out of small language models, without relying on one model's quirks. |
| 💻 **Runs on ordinary hardware** | Built for everyday laptops: 8 GB of RAM, no graphics card required. Ships with both CPU and Vulkan GPU runtimes, sizes the model to your memory, and unloads it in standby while idle. |
| 🎨 **Pleasant to live with** | A companion with personality that you can style, not a black box. |

### Where SPA is going

> **Small model. Big capabilities. Your intelligence.**

SPA aims to be a personal intelligence layer for your own computer: it **observes** what you
allow, **learns** how you work, and **acts** for you, checking its work as it goes. Four ideas
guide what comes next:

- **A harness built for small models**, so a model that fits on a laptop does work that usually
  needs a data centre.
- **A companion that is the control centre**: drop work on it, approve from it, and see what is
  running at a glance.
- **Execution you can check and undo**: the code, not the model, decides whether a step
  worked, and file changes can be rolled back.
- **Intelligence you own**: memory, skills and preferences stay on your device, survive a model
  change, and can be exported.

The full [vision](docs/vision.md) and [roadmap](docs/roadmap.md) explain the plan.

## ✨ Features

| | |
|---|---|
| 💬 **Chat and reason** | Ask questions, draft text and plan tasks in a freely resizable chat with clean Markdown and collapsible thinking and tool steps. Long chats are summarised so nothing important is lost. |
| 📁 **Work with your files** | Read, sort, rename and organise files in the folders you allow. |
| 🌐 **Research the web** | Search and read several pages at once, then answer with the sources named. |
| 🖥️ **Use your apps** | Read windows as text, fill whole forms in one checked step, launch Start-menu and Microsoft Store apps, and watch SPA act with its own pixel-art pointer that never moves your mouse. |
| 🧭 **Browse for you** | Open sites, read them and fill in forms in its own separate browser profile (Edge, Chrome or Brave), with a plain sign-in window for strict sites. Save your details once in an agent profile, and SPA fills them into forms after you allow it. |
| 🔌 **Connect tools (MCP Marketplace)** | Browse a built-in offline catalogue or search the official [MCP Registry](https://registry.modelcontextprotocol.io), connect remote services in one click (OAuth or API key) or with your own OAuth app or service account, with auto-reconnect and token refresh, or add local servers — keys stay in an encrypted store. |
| ⏰ **Automations, reminders & Inbox** | Set reminders, watch folders, files, websites or approved connected reads on a schedule, run rehearsed local routines, and review updates or queued actions in your Inbox. |
| ⚡ **Summon anywhere** | Press <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd> from any app to bring the companion to your cursor (optionally with your selected text), and rebind every shortcut in Settings. |
| 🧩 **Learn skills** | Add instructions SPA can follow for your recurring tasks, in the open Agent Skills format. SPA can draft new skills in quarantine; only you approve or edit them. |
| 🧠 **Remember what matters** | An "About you" profile, default apps for kinds of tasks, and notes you ask it to keep. You can see, edit and clear all of it. |
| 🧾 **Handle long tasks** | Works through bigger jobs step by step, can think longer if you turn that on, can switch to a stronger model you have downloaded when a task keeps failing, checks its outcome, and stops the moment you say so. |
| ↩️ **Undo a task** | Every file change is recorded. One click in the task report or companion HUD puts them all back, and deleted files go to the Recycle Bin. |
| 📎 **Show it files and screenshots** | Paste a screenshot, pick files, or drop them on the character to start a chat. Images stay on your computer and are never saved. |
| 📈 **Learn from its mistakes & routines** | Checks each step, remembers what fixed failures, learns from completed multi-step tasks without bloating context, and suggests memory updates or skills for your approval. |
| ☁️ **Cloud models, if you want** | Optional and off by default. Cloud replies are always labelled. |

### Safety by design

- **Approval cards** show exactly what SPA wants to do, and where data would go, bound to the
  exact action before it happens.
- **Manual, Auto, or per-tool rules.** Auto lets routine work run freely, but SPA still asks
  before paying, deleting or running programs, and before sending your data out or copying
  unrequested files after reading text written by others. You can also set **Default**,
  **Ask first**, or **Never ask** per tool in Settings. No setting turns off the question before
  a payment, before running code or before a change to what starts with Windows.
- **Your files stay yours.** SPA asks before it reads outside the folders you allowed, once per
  folder and task, and every time for files that hold keys, such as `.env`. Password stores,
  SSH keys and browser profiles are refused.
- **No made-up recipients.** SPA stops and checks before sending to an email address or phone
  number that neither you nor anything it read ever provided.
- **Least privilege & watch boundaries.** You choose the folders, tools, sites, MCP servers and
  background read grants SPA can reach. Automations run behind a firewall that cannot send
  messages or run arbitrary actions without your approval.
- **Prompt-injection aware.** Web pages, files and tool results are treated as data, never as
  instructions.
- **No telemetry.** SPA does not phone home. Secrets live in an encrypted store, never in settings
  files or logs.
- **An activity log you can read and clear.** It keeps what SPA did and decided, not the text of
  your files, pages or commands, for 30 days unless you choose otherwise.
- **A stop key** (<kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd> by default;
  customisable in Settings → Shortcuts, and can never be turned off).

### What leaves your computer

Nothing, until you ask for something that needs the internet. Then only this:

| When | What is sent, and where |
|---|---|
| You set up a model | The model file you approved downloads from Hugging Face (the starters are about 1.3 to 2.9 GB). Both the CPU and Vulkan graphics-card runtimes are bundled in the Windows installer; source builds can fetch the GPU runtime from llama.cpp on GitHub. Every file is checked against a pinned SHA-256. |
| You turn on vision | The model's vision file downloads from Hugging Face, after you press its button. |
| SPA searches or reads the web | Searches go to DuckDuckGo; pages are fetched from their own sites. |
| SPA uses the browser | Its own browser profile visits the sites the task needs. |
| You search the MCP Registry | Queries go to `registry.modelcontextprotocol.io` only when you press **Search MCP Registry**. The bundled Marketplace catalogue works offline. |
| You connect a remote MCP server | What SPA sends to that server's tools goes to its address (HTTPS only), and its icon may be fetched once and cached locally. |
| You turn on a cloud model | Your chat goes to the provider you chose: OpenRouter, or OpenAI through your ChatGPT plan. Images go only if you allow it. |
| You install SPA | If Windows lacks the WebView2 runtime, the installer fetches it from Microsoft. Windows 11 already has it. |
| SPA checks for a new version | Once a day, SPA reads one small file from this repository's Releases page on github.com. Nothing about you is sent, and you can turn it off in Settings → About. A signed update downloads and installs only when you press **Install and restart**. |

There is no telemetry and no crash reporting. Approval cards say where data would go before it is
sent.

### The companion

- Shows the agent's real state: listening, thinking, planning, using a tool, waiting for you,
  recovering from an error, done — plus a control-centre HUD with live steps, Inbox notices and
  one-click Undo.
- **Always within reach:** summon it to your cursor from any app (<kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd>
  by default), click, pat, drag it around, double-click to chat, or drop files on it to start a
  task.
- **Shows where it acts:** when working in app windows, SPA uses its own click-through pixel-art
  pointer that never moves your mouse and stays out of screenshots.
- Goes to sleep in its own bed after a while, and wakes when you need it.
- **Yours to style:** 8 hairstyles, 4 outfits, 18 accessories, 10 ready-made presets, reaction
  previews, eyes, skin tone and any colour you like, plus its size and opacity.
- **Even its bed:** 7 bed styles, 6 quilt patterns, 4 decorations and 3 night effects, all in your
  colours.

## 📦 Download

Previews are published on the [**Releases page**](../../releases). Each one includes the Windows
installer, its SHA-256 checksum, a quick start guide and the third-party notices.

| Platform | Status |
|---|---|
| Windows 11 (64-bit) | ✅ Developer preview |
| macOS | 🗓️ Planned |
| Linux | 🗓️ Planned |

**Requirements:** a 64-bit Windows 11 PC with an Intel or AMD processor, at least 8 GB of RAM and
5 GB of free disk space. A graphics card is optional.

> [!NOTE]
> SPA is a developer preview. The installers are not signed yet, so Windows SmartScreen warns
> before the first run. If your organisation blocks unsigned apps, wait for a signed build.

**Check the download** before you run it. In PowerShell, in the folder you saved it to:

```powershell
Get-FileHash .\SPA-Preview_0.4.4_x64-setup.exe -Algorithm SHA256
```

The hash must match the one in the `.sha256` file on the release page. Then run the installer.
When SmartScreen says *Windows protected your PC*, select **More info**, then **Run anyway**.

Once installed, SPA checks for newer versions automatically (Settings → About) and lets you
install signed updates in place whenever you choose.

## 🚀 Quick start

1. **Install** the preview and launch **SPA Preview** from the Start menu. The character appears
   on your desktop.
2. **Follow the welcome.** Tell SPA what to call you (optional), pick a model to run on your
   computer and approve its download, or point SPA to a GGUF model file you already have.
3. **Choose how often SPA asks:** Manual asks before anything risky; Auto handles routine work.
4. **Double-click the character** (or press <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd>) and
   ask for something, like *"Sort the PDFs in my Documents into folders by year."*
5. **Turn on more** in **Settings** when you are ready: app windows, the browser, the MCP
   Marketplace, automations, shortcuts, skills and default apps.

The [Windows quick start](docs/windows-quick-start.md) covers every setup step, uninstalling and
troubleshooting.

### Build from source

You need [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) with
[pnpm](https://pnpm.io), and [Rust](https://rustup.rs) with the platform build tools.

```powershell
git clone https://github.com/Zeyad-Diaa12/Small_Personal_Agent.git
cd Small_Personal_Agent
uv sync
cd companion
pnpm install
pnpm tauri dev   # starts the companion, which starts the agent core
```

Run the checks before you open a pull request:

```powershell
uv run pre-commit run --all-files   # format, lint, secrets scan
uv run pyright                      # types
uv run pytest                       # tests (offline, no real services)
cd companion; pnpm check; pnpm test # Svelte, TypeScript and unit tests
```

## ⚠️ Known limitations

- **Small models make mistakes.** SPA checks its work and asks before anything risky, but read
  what it did, especially for long or unusual tasks. Undo task is there when a file change was
  wrong.
- **Windows 11 on Intel or AMD only** for now. macOS, Linux and Arm PCs are planned.
- **Unsigned preview builds**, so SmartScreen warns on the first run (see [Download](#-download)).
- **Some apps are hard to read.** Windows that draw their own controls may need vision turned on,
  and some sites refuse automated browsers when you sign in; SPA then opens a plain window where
  you sign in yourself.

## 🏗️ Architecture

```mermaid
flowchart LR
    U([You]) -- chat, summon, approvals --> C[Desktop companion<br/>HUD · chat · inbox · settings]
    C <-- local, token-protected connection --> A[Agent core<br/>plans · checks permissions · logs]
    A --> M[(Language model<br/>on your computer by default)]
    A --> T[Tools<br/>files · web · apps · browser · MCP · automations · skills]
    A --> S[(Local storage<br/>chats · memory · audit log)]
```

The **agent core** (Python) runs the loop: understand, plan, act, check the result, report. Every
tool call passes one permission check and lands in the audit log. The **companion** (Tauri and
Svelte) is a separate desktop app. It draws the character, the chat and the settings, and shows
only events the core really sent. Models run through **llama.cpp** on your machine.

The [architecture overview](docs/architecture.md) and the [decision records](docs/decisions/)
go deeper.

### Repository layout

| Path | Contents |
|---|---|
| [`packages/`](packages/) | The agent core (`spa-core`) and the model interface (`spa-model`) |
| [`companion/`](companion/) | The desktop companion, its pixel art and the art generator |
| [`eval/`](eval/) | The evaluation harness, suites and safety gates |
| [`experiments/`](experiments/) | Self-contained, reproducible experiments |
| [`packaging/`](packaging/) | The scripts that build the release installers |
| [`docs/`](docs/) | [Vision](docs/vision.md), [roadmap](docs/roadmap.md), [architecture](docs/architecture.md), [decisions](docs/decisions/), [research](docs/research/) |
| [`AGENTS.md`](AGENTS.md) | Rules for contributors and AI coding agents |

## 🗺️ Roadmap

SPA is built in phases, each framed as a question to answer. The full plan is in
[docs/roadmap.md](docs/roadmap.md).

- [x] **Foundations and measurement:** decision process, an evaluation harness with safety gates
- [x] **Agent loop:** files, web, approvals, audit log, stop key, MCP, skills, memory, cloud models
- [x] **Companion:** a character driven by real agent events, fully customisable
- [x] **Computer use:** app windows, whole-form filling, SPA's own pointer and the browser *(hardening continues)*
- [ ] **Dependable small-model work** *(in progress)*: instant plain commands without the model,
      measured Auto thinking profiles and broader eval suites. *Done:* step and outcome checks,
      thinking effort controls (Auto is not used for any model yet), local model
      step-up, reflexes for proven skills, exact-action approvals, circuit breakers and undo this
      task.
- [ ] **The companion as the control centre:** zero-setup model choice, voice and signed
      installers. *Done:* Summon hotkey, HUD, Inbox, customisable shortcuts, drop files and signed
      in-app updates.
- [ ] **Awareness, by permission:** opt-in active context and battery/gaming tuning. *Done:*
      proactivity levels, Automations, reminders, Inbox and idle model standby.
- [ ] **Learning from the user:** Teach Mode, a private timeline and adapters trained for SPA.
      *Done:* post-task reflection, memory evolution and quarantined skill drafts.
- [ ] **Ecosystem:** macOS and Linux, a portable profile, working with other agents and sharing
      skills. *Done:* curated MCP Marketplace and official MCP Registry search.

## 🤝 Contributing

Contributions of every size are welcome: bug reports, fixes, features, tests, research notes,
pixel art, docs and translations. Start with [**CONTRIBUTING.md**](CONTRIBUTING.md). It explains
how to set up, the checks to run, and the few rules that keep SPA private, safe and honest.

- 🐛 **Found a bug?** [Open an issue](../../issues/new/choose): the form asks what you asked,
  what happened and what you expected.
- 💡 **Have an idea?** Open an issue first, so we can agree on the approach before you build it.
- 🧭 **Big change?** Technical choices are recorded as [decision records](docs/decisions/), so
  propose one before you build.

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## 🔒 Security

Please report security problems privately, through GitHub's private vulnerability reporting, as
described in the [security policy](SECURITY.md). Do not open a public issue for them.

## 🎨 The logo

The logo is SPA's companion itself: an original 48×48 pixel-art character, drawn for this project,
with messy brown hair, a friendly smile and a cream hoodie with a small robot emblem.

- **Colours:** navy `#1f2a44`, cream `#f4ecd8` and gold `#e3a832`, the same palette as the app.
- **Use it** crisp and at whole-number sizes (×2, ×3, ×4), never smoothed or stretched.
- **Source:** generated from text grids in [companion/art/](companion/art/); the app icons are in
  [companion/src-tauri/icons/](companion/src-tauri/icons/).

## 🙏 Acknowledgements

SPA stands on the shoulders of great open-source work, including
[llama.cpp](https://github.com/ggml-org/llama.cpp), [Tauri](https://tauri.app),
[Svelte](https://svelte.dev), the [Model Context Protocol](https://modelcontextprotocol.io),
[Playwright](https://playwright.dev), [cua-driver](https://github.com/trycua/cua) and
[uv](https://docs.astral.sh/uv/). Every release lists the third-party components it ships and their
licences.

## 📄 License

SPA's code and documentation are released under the [Apache License 2.0](LICENSE). Licences for
any future model weights and datasets will be decided and documented separately. Third-party
components keep their own licences.

<div align="center">
<sub>Made in the open, one small step at a time. If SPA helps you, a ⭐ helps others find it.</sub>
</div>
