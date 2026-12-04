# SPA first-preview fixes

**Date** 2026-12-03

**Branch** `docs/first-preview-review`

This record covers the implementation and verification that followed the [repository review](first-preview-review.md). The companion now opens first-run model setup, the Windows quit path returned exit code 0 in native testing, and the packaging experiment produced a single 32.89 MiB Windows x64 setup executable.

## Windows quit and process lifecycle

- **Quit SPA** uses one shutdown path for the tray and the companion menu. Shutdown asks the owned Python core to stop through its private control pipe, closes the WebViews on the native event loop, and allows a bounded wait before force-cleaning an unresponsive child. The same pipe lets a native **Stop** request reach the owned core during a WebView disconnect.
- The core uses a per-data-directory instance lock and removes its discovery file when it shuts down. Model startup runs outside the long-lived settings lock. A timed or superseded launch cleans up its child, and a post-start process exit updates model status. Managed inference uses an authenticated direct loopback connection with proxies and redirects disabled. [Native lifecycle](../../companion/src-tauri/src/core_process.rs) · [Core CLI](../../packages/spa-core/src/spa_core/cli.py) · [Model supervisor](../../packages/spa-core/src/spa_core/runtime/llama.py)

## Automatic first-run inference

- When the core reports that inference needs setup, the companion opens Settings on **Model**. On Windows x64 users can choose a pinned Qwen 3.5 2B or Gemma 4 E2B working model. The setup action shows the download size, source and license before the user starts it. **Use existing files** exposes the paths for offline or custom setups.
- SPA can use an existing configured runtime, the installer copy, or the pinned Windows CPU build of llama.cpp. Downloads enforce expected size and SHA-256, check free space, constrain HTTPS redirects and stage temporary files. Setup reports progress, allows cancellation and retry, and saves the selected paths before starting inference. The download tests use small controlled fixtures. A native chat exercised the actual local Qwen model. [Setup catalog](../../packages/spa-core/src/spa_core/runtime/setup.py) · [Download handling](../../packages/spa-core/src/spa_core/runtime/downloads.py) · [Model Settings](../../companion/src/features/settings/pages/ModelPage.svelte)

## Agent, tools and privacy

| Review item | Change |
| --- | --- |
| Pause, stop and task limits | The controller checks pause and cancellation around approval and before each tool invocation. Approval resolutions are coordinated with cancellation. Tool batches and task checkpoints are bounded. A stopped task prevents later calls in the batch. Actions already performed by an external tool may have side effects. [Controller](../../packages/spa-core/src/spa_core/agent/controller.py) · [Approval broker](../../packages/spa-core/src/spa_core/agent/approvals.py) |
| Context trimming and completion | Each trimming attempt reduces the measured prompt or returns an explicit failure. Empty or truncated model replies and failed shell commands now surface as failures. Slash skills use the ordinary validated and audited tool route. Agent cleanup also runs if initial audit persistence fails. [Context budget](../../packages/spa-core/src/spa_core/agent/context.py) · [Controller](../../packages/spa-core/src/spa_core/agent/controller.py) · [Shell tool](../../packages/spa-core/src/spa_core/tools/builtin/shell.py) |
| Filesystem policy targets | ZIP creation and extraction, web downloads and file moves or copies pass resolved paths to policy before execution. Archive plans check recursive paths and reject conflicting outputs. File output uses staging or exclusive creation where the action promises to preserve existing files. Text and Office reads are bounded, ZIP members are streamed, partial files are cleaned, and the audit viewer reads a bounded tail. [File tools](../../packages/spa-core/src/spa_core/tools/builtin/files.py) · [Archive tools](../../packages/spa-core/src/spa_core/tools/builtin/archive.py) · [Audit storage](../../packages/spa-core/src/spa_core/storage/audit.py) |
| Settings concurrency and recovery | Revisioned writes detect stale drafts, including drafts that could restore an old approval mode. Settings publishes committed state after saving it and retains an invalid configuration for inspection while starting with defaults. Chat transitions and submissions are serialized through the RPC handlers. [Settings storage](../../packages/spa-core/src/spa_core/config/store.py) · [RPC handlers](../../packages/spa-core/src/spa_core/api/handlers.py) |
| Connection recovery | The WebSocket verifies the expected core session and times out during startup. It buffers events during snapshot loading, deduplicates transcript replay and restores pending approvals from the snapshot. Approval wording reflects the actual risk and available choices. [Companion client](../../companion/src/core/client.svelte.ts) · [Approval presentation](../../companion/src/features/chat/format.ts) |
| MCP identity and secrets | Approval identities include the server ID and execution settings. Renaming a server preserves this identity. Changing its endpoint or command revokes inherited trust and retires the endpoint's credentials. Reflected secrets are redacted from success and error results and known sensitive fields are redacted for audit output. Existing OAuth integrations may need to sign in again because token ownership now includes the server configuration. [MCP adapter](../../packages/spa-core/src/spa_core/integrations/mcp.py) · [Secret storage](../../packages/spa-core/src/spa_core/storage/secrets.py) |
| Cleanup and evaluation | Removed unused history and chat-count wrappers and unused native connection fields. Connected download cancellation and memory close to callers. Added an evaluation flag, `--require-gates`, that fails when the selected suite contains no gates or a limit excludes a gate. Updated the repository and companion docs to reflect the runnable preview. [Evaluation CLI](../../eval/README.md) · [Companion instructions](../../companion/README.md) · [Roadmap](../roadmap.md) |

## Settings and companion UI

Settings uses a navy navigation rail and a lighter reading area, with grouped sections, a persistent status indicator and a compact selector at narrow widths. The Model page puts first-run setup ahead of hardware readouts and performance tuning. Progress and failures appear alongside the setup action. Advanced local paths can be expanded in place. The shared form styles and save tray give clearer focus, save, discard, retry and conflict states. The companion chat and Settings windows also account for small work areas. [Settings window](../../companion/src/windows/SettingsWindow.svelte) · [Form styles](../../companion/src/features/settings/form.css) · [Window placement](../../companion/src-tauri/src/placement.rs)

## Build the Windows installer

The verification below describes the original preview. A follow-up added a branded installer, bundled WebView2 and C++ runtime files, and a first-run walkthrough. [Current installer build](../../experiments/2026-12-03-windows-installer/README.md) · [Windows quick start](../windows-quick-start.md)

From the repository root on a Windows x64 builder with the existing companion prerequisites, run:

```powershell
uv sync --locked
pnpm --dir companion install --frozen-lockfile
./experiments/2026-12-03-windows-installer/build.ps1
```

The packaging experiment freezes the Python core, verifies and stages the pinned CPU runtime, and produces `SPA_0.1.0_x64-setup.exe` in `companion/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis/`. The release executable resolves both payloads relative to its installed location. The standard installer uses the existing WebView2 installation or its bootstrapper. The script offers `-OfflineWebView` for a build that carries the WebView2 installer. GGUF files are supplied locally or downloaded after confirmation. The experiment uses PyInstaller from an isolated build environment, with the release freezer decision still governed by ADR-0020. [Build experiment](../../experiments/2026-12-03-windows-installer/README.md) · [Packaging decision](../decisions/0020-packaging-distribution.md)

## Verification

| Check | Result |
| --- | --- |
| Python and evaluation | 313 tests passed. Ruff lint and format checks, Pyright and the generated sprite check passed. |
| Svelte and Rust | Svelte reported zero diagnostics and Vite built the production UI. Rust formatting, strict Clippy and the Rust test build passed. The Rust targets currently contain zero tests. |
| Native development | Ran a real local Qwen 3.5 2B chat through the core under `pnpm tauri dev --no-watch`, selected **Quit SPA** in the companion menu, and observed exit code 0 and removal of the discovery file. |
| Native release payload | Started the release companion with its staged frozen core and bundled llama.cpp from a directory with spaces using a system-only `PATH`. A real local Qwen chat completed. **Quit SPA** returned exit code 0 and removed the discovery file. |
| Settings | A fresh release data directory opened Model Settings automatically. Checked 960 × 700, 720 × 520 and 520 × 640 WebView2 viewports, including horizontal fit, the existing-file form, the unsaved-state indicator and Discard. |
| Installer | Built one unsigned x64 NSIS executable, 32.89 MiB. The generated installer recipe includes the frozen core and llama.cpp runtime. An installed-app run on a clean VM remains a release check. |

## Second review

On 2026-12-03 the fixes above were reviewed again, and the checks were run again: 320
Python tests passed (1 skipped, which needs symbolic-link rights), and ruff, pyright,
svelte-check, rustfmt and strict clippy were clean. A fresh data folder went through
first-run setup with existing files, and a real local chat was completed. These changes
followed:

| Area | Change |
| --- | --- |
| Model name | Choosing an existing model file kept the default name `qwen3.5-4b`, whatever the file was. The name picks the vision projector, so a 2B model would have loaded the 4B projector. A known model file now gets its own name. |
| Local-first | `model.external_url`, which can only be set by editing `config.json`, accepted any host. The supervisor now refuses a model server that is not on this computer, so prompts cannot leave the device while the chat shows "local". |
| Core start-up | `spa-core` caught every `OSError` while running and printed a single line without a traceback. Now only a failure to take the data-folder lock is reported that way. |
| Downloads | Redirects also accept Hugging Face's `*.huggingface.co` CDN hosts. The SHA-256 check is still what makes a file trusted. |
| Installer build | The build stopped in Windows PowerShell 5.1 when its output was redirected, because PyInstaller writes its log to stderr. Native tools now fail only on their exit code. Build inputs are cached and retried, staging folders no longer pile up (about 1 GB had built up), the result is summarized, and one `-WebView Bootstrapper\|Offline` option replaces the two switches. The default embeds the small bootstrapper, which keeps the setup about 280 MB smaller. |
| Uninstaller | Wording is clearer and the models choice shows how much space it frees. A damaged install (its core missing) can still be uninstalled; the data is kept, and the uninstaller says where it is. |
| Icons | Pixel icons are drawn at whole multiples of their 11-pixel grid, so they no longer blur at 12 or 14 px. The model line in the chat header is shorter so it fits. |

## Open follow-up from the review

- **Distribution.** A release workflow now builds the installer on a clean Windows runner, installs and uninstalls it, and ships third-party notices (2026-12-04, ADR-0020 note). Upgrade from an earlier build, the offline WebView2 variant and interactive data removal still need an end-to-end run. Public signing and the user-controlled updater remain release work and need a certificate and an updater key. [Release checklist](first-preview-review.md#release-acceptance)
- **Integration and hardware coverage.** The full multi-GB network download, hosted OAuth, tray shutdown during an active task, multi-monitor and high-DPI placement, and resource measurements across hardware tiers remain outside this verification run. The evaluation gate flag still needs to be exercised by a release job that also covers the production controller.
- **Policy and storage.** Generic third-party GUI and MCP actions can express effects the core cannot infer from names and schemas. Payments and code execution require approval when the adapter can identify them. A shared typed RPC contract, versioned config migrations, broader filesystem race coverage, audit rotation and a user-facing audit retention and deletion policy remain open. Chat deletion removes chat storage. Its independent audit events remain available. [Approval decision](../decisions/0027-approval-modes.md) · [Review findings](first-preview-review.md#reliability-and-maintainability)
- **Repository organization.** The repository status and run instructions now match the code. The original review's question about which conventional source subdirectories need their own READMEs remains open. [Repository structure](first-preview-review.md#repository-structure-and-file-organization)
