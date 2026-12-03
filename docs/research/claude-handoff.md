# SPA conversation handoff for Claude

**Date** 2026-12-03
**Repository** Small Personal Agent
**Branch** `docs/first-preview-review`
**Base** `3e70d16` from merged `main`

## Repository state

The branch contains local edits and untracked files. No commits or pushes were made during this work. Check `git status --short --branch` and the working-tree diff before editing. Preserve the untracked source, documents and packaging experiment.

SPA is a local-first personal agent with a Tauri 2 and Svelte 5 desktop companion, a Python core, and llama.cpp inference with GGUF models. The companion uses authenticated JSON-RPC over a loopback WebSocket. Qwen and Gemma are working models. Final model selection and the public release freezer decision remain open. [Repository rules](../../AGENTS.md) · [Architecture](../architecture.md) · [Packaging ADR](../decisions/0020-packaging-distribution.md)

## Conversation chronology

1. The user requested a detailed review of the entire repository, including its structure, design, coding patterns, logic defects, unused code, tests, and options for a single installer. They had merged and deleted the previous GitHub branch and asked to sync from merged main, create a branch, and put the findings in Markdown.
2. They reported that **Quit SPA** after running `pnpm tauri dev` produced a Chromium `Chrome_WidgetWin_0` unregister message with Win32 error `1412` and exit code `4294967295`. They also wanted SPA to set up llama.cpp and the model itself without asking recipients to provide files.
3. They asked to implement the review fixes on the branch, record what was fixed and make a significant Settings UI polish pass.
4. They asked whether the installer could be sent as-is, requested a polished step-by-step installer and setup flow, and wanted onboarding after model setup that explains what SPA does and how to use it.
5. They asked for an uninstaller with selective removal, including an option to remove managed models, and for a simpler model download and setup experience. The goal was for a typical recipient to receive just the installer.
6. They requested this handoff for Claude as a Markdown file only.

## Review and first implementation

The review identified risks in Windows shutdown, stop and pause behavior, context fitting, filesystem approval targets, stale Settings writes, reconnects, MCP identity and credentials, download integrity, and release verification. It also covered the directory and package layout, architecture, clean code, unused wrappers and fields, and the evaluation harness. [Original repository review](first-preview-review.md)

- **Lifecycle.** The tray and companion menu share a quit path. Tauri asks its owned Python core to stop through the managed control pipe, closes the WebViews and uses a bounded cleanup fallback. The core uses a per-data-directory lock. The llama.cpp supervisor handles startup failures, deadlines and later child exits.
- **Agent and policy.** Pause and stop are checked around approvals and before each tool call. Context trimming either reduces the prompt or returns an explicit failure. Tool batches and task checkpoints are bounded. Archive, copy, move and download paths are resolved before the policy decision so approval applies to the execution destination.
- **Settings and reconnect.** Revisioned writes prevent stale drafts from restoring an older approval mode. The WebSocket verifies the expected core session, restores state and pending approvals, and deduplicates replay. Config recovery preserves malformed config files for inspection.
- **MCP and storage.** Permission identity is tied to stable server identity and execution configuration. A changed endpoint or command retires inherited trust and scoped credentials. Echoed known secrets are redacted. Some existing OAuth integrations may need to sign in again. Audit-tail and selected file reads are bounded.
- **Maintenance and evaluation.** Removed unused wrappers and native connection fields. Wired download cancellation and memory cleanup. Added evaluation `--require-gates` so a release check can reject missing or filtered safety gates. The detailed fix report records remaining architectural work. [Fix report](first-preview-fixes.md)

## Installer, Settings and onboarding

The shareable build is **SPA Preview 0.1.0 for Windows x64**. A branded per-user Tauri NSIS wizard installs the companion, frozen Python core, pinned llama.cpp CPU runtime, Microsoft C++ runtime files and offline WebView2 setup. The default install folder is `%LOCALAPPDATA%\SPA Preview`. Core data stays under `%LOCALAPPDATA%\SPA`. The earlier experiment registered as **SPA**, so Windows may list both installs separately. Both share the standard core data directory. The preview is unsigned.

Model setup opens **Settings → Getting started** when needed. Settings keeps SPA’s navy, cream and gold palette and original pixel art. It adds grouped navigation, a compact layout, clearer save and conflict feedback, and a model chooser with sizes and recovery actions. Once the model is ready, the walkthrough explains chat, approvals and stopping tasks. It places an editable example in the real composer and waits for the user to send it. The walkthrough is skippable and replayable from Settings.

The working starter choices are **Qwen 3.5 2B** at about **1.28 GB** and **Gemma 4 E2B** at about **2.84 GB**. SPA obtains the weights after the user confirms. A fresh download requires internet access. An existing compatible GGUF works for offline setup with the bundled runtime. This follows ADR-0020, which keeps weights outside the installer. Model revisions, expected sizes and SHA-256 are pinned. Setup shows progress, free-space failures, verification and startup. Partial downloads can resume across app restarts. Retained models are checked and reused locally. A bad saved model requires a fresh download confirmation. Newly downloaded vision projectors live in SPA-managed model storage. [Quick start](../windows-quick-start.md) · [Model setup UI](../../companion/src/features/settings/pages/ModelSetup.svelte) · [Downloader](../../packages/spa-core/src/spa_core/runtime/downloads.py)

## Selective uninstall

Open **Windows Settings → Apps → Installed apps → SPA Preview → Uninstall**. Run the updated installer first if an older preview is installed and its uninstaller lacks these choices.

| Optional removal | Scope |
| --- | --- |
| Downloaded models and inference files | SPA-managed GGUF weights, downloaded projectors, partial model files and managed inference files. |
| Chats, saved notes and activity logs | Chat and memory databases and their journal files, audit records and local inference logs. |
| Settings, saved connections, skills and app cache | Config and its backups, saved integration credentials, local skills and SPA’s dedicated WebView profile. |

The app and shortcuts are removed on uninstall. All three data choices start unchecked. **Select all data** checks them together. An ordinary silent uninstall keeps data, and explicit `/DELETEAPPDATA` selects the three groups in silent mode. Updates preserve data. Cleanup uses the core lock and refuses redirected cleanup roots. The installed core handles the choices before the installer removes its executable. The cleanup scope covers standard SPA-managed locations, and external model files, unknown files, and shared Windows components remain available. [Uninstaller UI](../../experiments/2026-12-03-windows-installer/uninstaller.nsh) · [Cleanup code](../../packages/spa-core/src/spa_core/storage/preview_cleanup.py)

## Latest installer and build

| Item | Value |
| --- | --- |
| Executable | `SPA Preview_0.1.0_x64-setup.exe` |
| Bundle directory | `companion/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis/` |
| Size | 332,931,395 bytes, about 317.51 MiB |
| SHA-256 | `65eaa9fecb1380507cf830a71565e7a10be04456c1f9499ae6ccd78bcc28eec8` |
| Side files | The same directory contains a `.sha256` file and a copy of `windows-quick-start.md`. |
| Distribution state | Unsigned Windows x64 preview. The installer and staging payloads are ignored local build outputs. |

From the repository root on a Windows x64 build machine with the companion build prerequisites:

```powershell
uv sync --locked
pnpm --dir companion install --frozen-lockfile
./experiments/2026-12-03-windows-installer/build.ps1
```

The script verifies pinned build inputs, stages the frozen core and runtime, and uses a pinned upstream Tauri NSIS template with the custom removal page. `-PrepareOnly` stages the payload. The default build embeds offline WebView2 and `-OnlineWebView` produces a smaller variant. In the final build, an upstream llama.cpp download ended early and a first bundling attempt encountered a DNS failure. Packaging recovered using the previously verified payload from the same runtime pin, a newly frozen core and a successful NSIS bundle retry. [Build instructions and implementation](../../experiments/2026-12-03-windows-installer/README.md)

## Verification and remaining work

| Check | What was verified |
| --- | --- |
| Automated | Final Python run reported **320 passed and 1 skipped**. The skipped test required Windows symbolic-link privileges. A separate native Windows junction test confirmed the cleanup helper refused the redirected folder and preserved its target. Ruff, Pyright, Svelte diagnostics and Vite build passed. Earlier Rust format, Clippy and test-build checks passed. The Rust targets contained zero unit tests. |
| Shutdown | Development and release runs completed real local Qwen chats, then **Quit SPA** returned exit code **0** and removed the core discovery file. The exit status and cleanup were verified. |
| Settings and onboarding | Inspected native WebView2 renders at 960 × 700, 720 × 520 and 520 × 640. Exercised the walkthrough, skip and replay, setup with existing or retained weights, and editing and sending the chat example. |
| Real model download and reuse | Seeded an isolated partial Qwen model using bytes from a known local model. The release app fetched the final **256 KiB** from the real CDN, verified the completed checksum, loaded the model and completed a chat. A separate run loaded a retained model without fetching weights again. A full fresh multi-GB transfer from zero was outside final verification. |
| Native uninstall | Exercised the native choice page and frozen cleanup helper with isolated fixture data. Verified that the default kept everything, models-only kept the other categories, and Select all removed seeded SPA data while preserving an external GGUF. Built and hashed the final full installer. |
| Open release checks | Clean Windows VM install, upgrade and uninstall of the final bundle, a full fresh model download, public code signing, and updater release work. See the original report for pending policy, retention, typing and platform coverage. |

## Where to continue

- Read the [Windows quick start](../windows-quick-start.md) for the current recipient experience.
- Read the [installer experiment](../../experiments/2026-12-03-windows-installer/README.md) for the reproducible build recipe.
- Use the [original review](first-preview-review.md) and [fix report](first-preview-fixes.md) to distinguish the baseline, implemented changes and open follow-up.
- Follow [AGENTS.md](../../AGENTS.md) and the relevant ADRs before changing dependencies, distribution or data handling. Keep model downloads user-confirmed and data deletion opt-in. Do not commit or push without a user request.
