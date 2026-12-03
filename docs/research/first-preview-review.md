# SPA repository review and Windows installer plan

- **Date** 2026-12-03
- **Question** What needs to change to ship and operate SPA as a standalone Windows app?
- **Sources** The reviewed tree at `19f57d7`, identical to the merged `main` tree at `3e70d16`, the repository ADRs, local checks, and the reported Windows quit failure.
- **Summary** The preview runs from a developer checkout. Public distribution requires a self-contained installer, automatic inference setup and reliable shutdown and approval controls.

SPA is an integrated developer preview. The repository already has the right process boundaries for a Windows installer. The quickest path is the existing Tauri NSIS target with a frozen Python core and a pinned Windows llama.cpp runtime. The current launcher depends on `uv` and the build machine's checkout, so an NSIS build from this configuration alone cannot serve as a standalone install. The main release risks are cancellation, filesystem policy enforcement, and recovery when the companion or core disconnects. [Production bundle configuration](../../companion/src-tauri/tauri.conf.json#L34) · [Core launcher](../../companion/src-tauri/src/core_process.rs#L50) · [ADR-0020](../decisions/0020-packaging-distribution.md)

Changes since this review are recorded in [First preview fixes](first-preview-fixes.md).

## P2 Quit SPA returns a nonzero exit code on Windows

**Observed.** Start the companion on Windows with `pnpm tauri dev`, wait for the window,
then choose **Quit SPA**. The reporter observes the failure on every attempt. The Chromium
diagnostic says `Failed to unregister class Chrome_WidgetWin_0. Error = 1412`. pnpm then
reports `ELIFECYCLE` with exit code `4294967295` (`0xFFFFFFFF`). Windows defines
`1412` as `ERROR_CLASS_HAS_WINDOWS`, which means windows still existed for that class
when unregistration was attempted. The relationship between the two messages and the
process that produced the exit code remain unverified. [Microsoft Win32 error codes](https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--1300-1699-)

**Investigation.** Both the tray action and the companion's quit command call
`app.exit(0)`. The shell stops the core in `RunEvent::Exit`, using synchronous
process-tree termination on Windows. Capture the order of exit requests, window teardown
and child exits. Check the tray and companion menu paths with Settings open and closed,
with the core loading or idle, and in both development and an installed build. Use the
result to decide whether window teardown, child supervision or the dev runner needs the
fix. [Tray quit handler](../../companion/src-tauri/src/tray.rs#L53) · [Companion quit command](../../companion/src-tauri/src/windows.rs#L30) · [Exit handler](../../companion/src-tauri/src/lib.rs#L39) · [Core process cleanup](../../companion/src-tauri/src/core_process.rs#L127) · [Tauri exit API](https://docs.rs/tauri/2.13.0/tauri/struct.AppHandle.html#method.exit)

**Acceptance.** Quit closes the SPA windows and tray entry, stops SPA-owned core and model
processes, and returns success through the dev runner and the installed executable. A
second launch starts cleanly. Confirm this on a supported Windows and WebView2 build.

## P1 First launch requires manual llama.cpp and model setup

**Current behavior.** The Model page asks the user to enter both a `llama-server.exe` and
a GGUF file path. Profiles configure model settings from the hardware. The downloadable
items are vision projectors. A new user with neither file cannot start a chat until they
find and configure the inference runtime and weights themselves. [Model page](../../companion/src/features/settings/pages/ModelPage.svelte#L234) · [Runtime startup](../../packages/spa-core/src/spa_core/runtime/llama.py#L53) · [Projector download](../../packages/spa-core/src/spa_core/app.py#L244)

**Expected behavior.** Expose first-run setup before any model is needed. Automatically
detect the platform and hardware, use the packaged llama.cpp runtime when present, and
offer a compatible working GGUF with its size and license. If a supported developer
preview lacks the runtime, an in-app setup flow could fetch a pinned, verified Windows
release and its required DLLs after the user confirms. Show the downloads required and
their total size in one confirmation. SPA then obtains and verifies the files, starts
`llama-server` locally, checks readiness and saves the working configuration. Retain the
option to select existing files. The candidate recommendation follows the hardware
profile and leaves the final model choice open under Q-002. [ADR-0020](../decisions/0020-packaging-distribution.md) · [ADR-0009](../decisions/0009-artifact-storage.md) · [Model selection question](../decisions/open-questions.md) · [Hardware profiles](../../packages/spa-core/src/spa_core/runtime/profiles.py)

**Acceptance.** A clean Windows install reaches its first local chat through the setup
screen with zero manually entered file paths. The user approves any downloads first.
Setup reports progress and offers cancellation and retry. Interrupted or invalid files
stay inactive, and a later launch reuses the verified files and works offline.

## Windows installer

### What the existing bundle contains

Tauri's build hook runs Vite and embeds the frontend and its imported sprite assets. The NSIS bundle is enabled, with icons and an application identifier. There is no staged Python executable or llama.cpp payload in the bundle configuration. The shell uses `CARGO_MANIFEST_DIR` to compute a development checkout path and runs `uv run --offline --package spa-core spa-core` from there, including in release builds. The core then expects a configured `llama-server.exe` and GGUF path. The Model page offers hardware-based profiles and verified vision-projector downloads. GGUF acquisition still needs first-run setup. [Tauri configuration](../../companion/src-tauri/tauri.conf.json#L5) · [Core launcher](../../companion/src-tauri/src/core_process.rs#L48) · [Model setup](../../companion/src/features/settings/pages/ModelPage.svelte#L234) · [Projector download](../../packages/spa-core/src/spa_core/app.py#L244)

### Recommended build

1. **Target Windows x64 and the current user for the first preview.** Keep Tauri as the installer builder. Start the freezer experiment with PyInstaller `--onedir`, using a tiny entry point that calls `spa_core.cli.main()`. Build on Windows with a pinned Python 3.12 environment and the locked runtime packages for `spa-core` and `spa-model`. Include the frozen executable and its support files. Exercise imports and data loading for the MCP SDK, WebSockets, JSON Schema, SQLite and TLS in the frozen build. One directory inside NSIS still gives users one setup file. The one-directory layout also saves self-extraction at each core start. ADR-0020 calls for measuring the freezer choice by startup, size, memory and antivirus results. Record the accepted choice and pin the tool before adding build dependencies. [Python entry point](../../packages/spa-core/src/spa_core/cli.py#L13) · [Core dependencies](../../packages/spa-core/pyproject.toml#L9) · [ADR-0020](../decisions/0020-packaging-distribution.md) · [PyInstaller operating modes](https://pyinstaller.org/en/stable/operating-mode.html)

2. **Stage the llama.cpp runtime alongside the core.** Select a version tested with both working model families and start with the Windows x64 CPU distribution for the packaging smoke test. Stage `llama-server.exe` with its required DLLs and redistribution notices. Pin the release and checksum in the build inputs. Match the CPU profile to this build and measure time to first answer on T1 and T2 hardware before advertising performance. The runtime selection for GPU support should follow those measurements. [Hardware profiles](../../packages/spa-core/src/spa_core/runtime/profiles.py#L116) · [Model selection question](../decisions/open-questions.md) · [Official llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases/)

3. **Launch the installed executables by absolute path.** Add a release branch in the Rust launcher that resolves the resource directory and spawns the frozen core, then passes the bundled llama-server path as its runtime default. Keep support for the user's configured inference binary. Use a structured executable path and argument list, and set a valid working directory for the child. Pin ownership of the core to one companion and one data directory. Keep its logs in app data and report exit or startup failure to the UI. Set up a graceful shutdown path and bounded process-tree cleanup, then validate close, restart and upgrade on Windows. Keep `uv` and the Vite origin in the development launch path. [Rust launch and shutdown](../../companion/src-tauri/src/core_process.rs#L50) · [Core shutdown](../../packages/spa-core/src/spa_core/app.py#L336) · [Tauri resource mapping](https://v2.tauri.app/develop/resources/)

4. **Keep model setup user-controlled.** Let first launch open Settings with the core running and a clear choice between selecting an existing GGUF and downloading a compatible working model after confirmation. Extend the checksum-verified download flow for weights, including source, license, exact size, free-space check, progress and cancellation. Verify the immutable file before selecting it. Store app-managed downloads under per-user app data and preserve user-selected paths outside it. For an offline install on a PC that lacks WebView2, use the `offlineInstaller` option and provide the GGUF separately. An already installed WebView2 and a local GGUF are enough for offline setup once the Windows runtime payload is ready. [Model catalog](../../packages/spa-core/src/spa_core/runtime/profiles.py#L29) · [Download implementation](../../packages/spa-core/src/spa_core/runtime/downloads.py#L47) · [Tauri Windows installer](https://v2.tauri.app/distribute/windows-installer/#webview2-installation-options)

5. **Give optional integrations clear prerequisites.** Computer use can stay off for the first installer. Its existing settings detect a separately installed cua-driver. Freeze changes `sys.executable` to the core's own executable, so the present Python skill-script fallback is unsuitable when the user has no interpreter installed. Require an explicitly discoverable interpreter for optional Python or JavaScript scripts and show an actionable message when one is missing. Exercise llama-server, PowerShell and stdio MCP subprocesses under the freezer's Windows DLL search environment. [Driver discovery](../../packages/spa-core/src/spa_core/integrations/cua.py#L85) · [Skill interpreters](../../packages/spa-core/src/spa_core/tools/builtin/skills.py#L83) · [PyInstaller runtime information](https://pyinstaller.org/en/stable/runtime-information.html#using-sys-executable-and-sys-argv-0) · [PyInstaller child-process considerations](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#windows)

Merge this example into `tauri.conf.json` after a packaging script stages both directories under `src-tauri/packaging/stage/`. Use Tauri's resource mapping to preserve the folder contents. Include `webviewInstallMode` when offline installation must work without an existing WebView2 runtime. [Tauri bundle and NSIS settings](https://v2.tauri.app/reference/config/#nsisconfig) · [Tauri bundle resources](https://v2.tauri.app/develop/resources/)

```json
{
  "bundle": {
    "targets": ["nsis"],
    "resources": {
      "packaging/stage/spa-core/": "runtime/spa-core/",
      "packaging/stage/llama/": "runtime/llama/"
    },
    "windows": {
      "nsis": { "installMode": "currentUser" },
      "webviewInstallMode": { "type": "offlineInstaller" }
    }
  }
}
```

After staging the payloads and wiring release startup, run this from the repository root on a Windows builder. The resulting setup executable is under `companion/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis/`. These flags were checked against the installed Tauri CLI. `--no-sign` is for a clearly labeled internal preview. [Tauri NSIS build](https://v2.tauri.app/distribute/windows-installer/) · [Preview signing policy](../decisions/0020-packaging-distribution.md)

```powershell
Set-Location companion
pnpm install --frozen-lockfile
pnpm tauri build --target x86_64-pc-windows-msvc --bundles nsis --ci --no-sign -- --locked
```

### Release acceptance

- Run the setup in a clean Windows x64 VM as a standard user. Install into a path with spaces and launch from the Start menu without source files, `uv`, or a system Python on the machine. Check the offline WebView2 path if selected. Confirm the core starts, the companion connects, a local GGUF loads, a chat finishes, and a harmless approved tool action appears in the audit log.
- Exercise cold launch, open Settings during startup, stop during a task, quit, relaunch, upgrade from the previous build and uninstall. Check for leftover core and llama-server children. Preserve app data on ordinary upgrades and offer explicit data removal at uninstall as ADR-0020 specifies. Leave user-selected model files outside app data under the user's control.
- Add a Windows release job that stages reproducible inputs and publishes the installer checksum, dependency notices, version and build provenance. Keep Authenticode signing credentials outside Git. Sign the public installer and executables, and wire the signed Tauri updater with user-controlled installation and the option to disable update checks. Track the installer size, launch latency, steady-state RAM and compatibility against the hardware tiers. [ADR-0020](../decisions/0020-packaging-distribution.md) · [Hardware tiers](../decisions/0003-target-hardware-tiers.md) · [Windows code signing](https://v2.tauri.app/distribute/sign/windows/) · [Tauri updater](https://v2.tauri.app/plugin/updater/)

## Repository structure and file organization

The checkout contains 381 tracked files. Product code, evaluation, design inputs and versioned decisions have distinct homes.

```text
packages/
  spa-core/src/spa_core/
    api/           Local WebSocket and JSON-RPC commands
    agent/         Controller, approvals, chat state, prompts and compaction
    policy/        Risk, grants and filesystem rules
    tools/         Tool contracts, registry and built-ins
    integrations/  MCP, OAuth and managed computer use
    runtime/       llama.cpp, hardware profiles and downloads
    storage/       Chats, audit, memory, MCP secrets and user skills
    config/        Settings types and persistence
    app.py         Service composition and lifecycle
  spa-core/tests/  Tests grouped by runtime concern
  spa-model/       Backend protocol, shared model types and adapters
companion/
  src-tauri/       Native shell, tray, window placement and core launcher
  src/             Svelte windows, RPC client and feature components
  art/             Source pixel art and deterministic generator
  assets/          Generated sprites and metadata bundled by the UI
  dev/             Developer sprite preview
eval/              Scripted and model-driven evaluation suites and fixtures
experiments/       Model benchmarks and design trials
docs/              Architecture, vision, roadmap and ADRs
.github/           CI and contribution workflow
```

The `src/` layout, domain tests, package READMEs and lockfiles make the monorepo easy to navigate. `docs/architecture.md` is the best entry point for tracing a request or adding a tool. The companion correctly keeps Rust platform code outside Svelte feature modules and keeps art authoring apart from production assets. The product installer can stage the runtime packages, asset bundle and notices from this layout while leaving evaluation fixtures and development tools out of the payload. [Architecture](../architecture.md) · [Companion map](../../companion/README.md) · [Package map](../../packages/README.md)

The root README still describes the companion app as unwritten and lists only `spa-model` under packages. The roadmap marks Phase 0 current while documenting a Phase 2 preview, and the opening of `AGENTS.md` says the stack is undecided before enumerating the accepted stack. Update the status language to reflect overlapping research and a runnable preview. The tree has 12 tracked directories outside `.github` without their own README under the literal repository rule, including `docs/`, `eval/src/spa_eval/`, `eval/tests/`, `companion/src-tauri/src/` and Python package subtrees. Decide whether the rule should cover generated and conventional subdirectories before adding boilerplate. Simple relative Markdown link destinations resolved during the check. [Root README](../../README.md) · [Roadmap](../roadmap.md) · [Repository rules](../../AGENTS.md)

## System design

A user instruction crosses from the Svelte companion to the Python core over authenticated WebSocket JSON-RPC on `127.0.0.1`. `Application` wires the controller to storage, the permission engine, integrations and the model backend. The controller constructs a bounded prompt and calls llama.cpp through `spa-model`. A model-proposed action goes through schema validation, policy and any approval before the controller calls the tool. The controller records audit and transcript data and emits the events that drive the companion. SQLite holds chats and notes. MCP credentials use a separate DPAPI store on Windows. [Architecture](../architecture.md) · [Composition root](../../packages/spa-core/src/spa_core/app.py#L43) · [Permission engine](../../packages/spa-core/src/spa_core/policy/engine.py#L64)

The process separation is appropriate for local inference, fault isolation and Windows distribution. The shared model protocol lets production and evaluation use the same model message types and has a scripted backend for deterministic tests. The tool metadata gives one policy a common language for filesystem, shell, network and MCP actions. Bundled UI assets and text-only rendering for model output reduce the application's webview exposure. It is also worth preserving the shared transcript reducer and the art generator's reproducibility check. [Model types](../../packages/spa-model/src/spa_model/types.py#L13) · [Tool contract](../../packages/spa-core/src/spa_core/tools/base.py#L36) · [Webview CSP](../../companion/src-tauri/tauri.conf.json#L29) · [Rich-text rendering](../../companion/src/ui/RichText.svelte#L1) · [CI sprite check](../../.github/workflows/ci.yml#L44)

Treat the approval boundary as the controlling design constraint. It currently relies on declarations made by each adapter and on the companion connection. A general-purpose GUI or MCP call can perform a side effect that the caller cannot infer from a tool name or JSON schema. For example, the payments check applies to calls marked `money`, while the generic MCP wrapper marks calls `external` and computer-use calls carry `computer`. Put conservative defaults on newly discovered capabilities and calibrate the product's Auto-mode wording to actions the policy can classify. [Approval rules](../../packages/spa-core/src/spa_core/policy/engine.py#L110) · [External tool metadata](../../packages/spa-core/src/spa_core/integrations/mcp.py#L221) · [Computer-use adapter](../../packages/spa-core/src/spa_core/integrations/cua.py#L189)

## High-priority code findings

### P1 Pause and stop can leave actions running

The controller checks pause and cancel around model generation. The inner loop then executes every proposed call without another checkpoint between calls. In a synthetic batch, the first in-memory tool called `stop()`, the second still ran, and only afterward did the controller emit cancellation. A similar gap exists when an approval is opening at the same time as cancellation. The global shortcut and tray menu send a WebView event, and the companion silently catches a failed stop RPC. Add checkpoints before each call and after approval, make opening and resolving approvals atomic with task cancellation, and give the native stop control a reliable path when the WebView is disconnected. Define how running tools report cancellation and interrupt or terminate their work where the adapter supports it. [Controller batch](../../packages/spa-core/src/spa_core/agent/controller.py#L286) · [Approval broker](../../packages/spa-core/src/spa_core/agent/approvals.py#L35) · [Tray stop](../../companion/src-tauri/src/tray.rs#L50) · [WebView stop handler](../../companion/src/windows/CompanionWindow.svelte#L159)

### P1 Context trimming can loop indefinitely

`fit()` repeatedly trims the largest tool result down to a minimum payload. The truncation notice makes the string longer than that minimum, so the same result remains eligible even when trimming cannot reclaim meaningful space. The synthetic test with an over-budget prompt and an ordinary tool result entered `fit()` and timed out. The task cannot reach its next cancellation checkpoint in this loop. Make every iteration reduce measured size or return `False`, and test a budget that remains impossible with all tool results at their minimum. [Context budget](../../packages/spa-core/src/spa_core/agent/context.py#L72) · [Controller model call](../../packages/spa-core/src/spa_core/agent/controller.py#L439)

### P1 Filesystem decisions can use a different path from execution

The policy checks the paths declared in tool metadata. `zip_files` can rewrite the output suffix after policy checks it. `download_file` resolves the filename inside a destination directory inside the runner. The overwrite check misses these effective output paths, and recursive archive input and extraction inspect children outside the policy's declared read/write list. This can misclassify an overwrite or miss a protected descendant. Have filesystem tools prepare a bounded plan with the actual canonical read and write targets before the policy decision, then use those same targets for execution. Recheck state at the write boundary, and use exclusive creation where a tool promises to preserve existing files. [Archive runner and policy metadata](../../packages/spa-core/src/spa_core/tools/builtin/archive.py#L26) · [Download destination](../../packages/spa-core/src/spa_core/tools/builtin/web.py#L58) · [Overwrite check](../../packages/spa-core/src/spa_core/tools/base.py#L115) · [Policy path checks](../../packages/spa-core/src/spa_core/policy/engine.py#L86)

### P1 Saving stale Settings can restore Auto approval

The Settings window loads a complete settings object and saves the complete draft. On `settings.changed` it refreshes the tools list while retaining the original draft. A user can switch from Auto to Manual in chat, then save an unrelated edit in an older Settings window and restore the previous mode. Core writes also share a fixed temporary file and publish the new in-memory object before saving it. Apply field-scoped changes against a settings revision, serialize reads that modify settings through durable writes, and surface conflicts instead of accepting a stale full replacement. Refresh clean fields when another client updates settings. [Settings save](../../companion/src/features/settings/store.svelte.ts#L46) · [Window event handler](../../companion/src/windows/SettingsWindow.svelte#L32) · [Mode RPC](../../packages/spa-core/src/spa_core/api/handlers.py#L165) · [Config write](../../packages/spa-core/src/spa_core/config/store.py#L41)

### P1 A reconnect can get stuck after authentication

The WebSocket open promise resolves after the initial state and chat fetches. If either rejects after authentication, the outer promise stays pending. The retry callback then sees the startup flag and returns. A fake socket that disconnected during the state fetch reproduced one connection attempt, an unsettled startup promise and no successful retry. Route auth, sync, timeout and close through one connection lifecycle. Use the existing session and sequence fields to reconcile snapshots with live events before mutating the display. A reconnect should restore complete pending-approval details, including data egress and app-scoped grants. [WebSocket lifecycle](../../companion/src/core/client.svelte.ts#L50) · [State and chat sync](../../companion/src/core/client.svelte.ts#L127) · [Event contract](../decisions/0013-agent-event-contract.md) · [Pending approval snapshot](../../packages/spa-core/src/spa_core/agent/approvals.py#L23)

### P1 MCP permission identity follows display names

Server names are sanitized and truncated into tool prefixes. The registry overwrites duplicate keys when it builds a dictionary, and grants and risk overrides use those same names. Editing an endpoint can retain permissions associated with its former tool names. Also, the policy uses the string `builtin` to identify internal tools while the MCP wrapper derives `source` from the server's display name. Use a typed origin and a stable server ID plus tool ID for permissions. Reject ambiguous or reserved aliases, scope grants to the relevant target and make an endpoint change invalidate prior trust until reviewed. [MCP alias creation](../../packages/spa-core/src/spa_core/integrations/mcp.py#L40) · [MCP tool wrapping](../../packages/spa-core/src/spa_core/integrations/mcp.py#L219) · [Registry](../../packages/spa-core/src/spa_core/tools/registry.py#L32) · [Auto trust and grants](../../packages/spa-core/src/spa_core/policy/engine.py#L136)

## Reliability and maintainability

| Priority | Area | Finding and change |
| --- | --- | --- |
| P2 | Agent budgets and task completion | `max_steps` limits model turns. A turn may contain several tool calls and the controller has no task-wide execution deadline. A truncated model reply can be reported as a completed answer. Count calls and retries, track an execution deadline separately from time spent waiting for approval, and handle length or missing-answer states explicitly. The richer planning and verification state machine in ADR-0016 remains preview work. [Controller](../../packages/spa-core/src/spa_core/agent/controller.py#L286) · [ADR-0016](../decisions/0016-agent-loop-architecture.md) |
| P2 | Startup and shutdown | The shell treats any TCP listener on the recorded port as a live core. It reuses the discovery record before authenticating the listener. Quit force-kills the child tree, bypassing the Python cleanup path. Concurrent app launches also share the connection file. Verify ownership and session, serialize startup per data directory and close or reap managed children deterministically. [Discovery](../../companion/src-tauri/src/core_process.rs#L84) · [Shutdown](../../companion/src-tauri/src/core_process.rs#L127) |
| P2 | llama.cpp lifecycle | Startup holds the model lock while waiting up to three minutes. A spawn failure can leave status at `starting`, and the ready state is not reconciled after a later child exit. A failed backend check can leave the child running. Add a cancellable readiness deadline, explicit cleanup on failure, exit monitoring and generation-aware model restarts. [LlamaServer](../../packages/spa-core/src/spa_core/runtime/llama.py#L42) |
| P2 | Inference transport | The core protects its companion WebSocket, but managed inference has no per-instance authentication. The backend checks the initial loopback URL and uses the standard URL opener for later requests. Enforce direct loopback requests for the installed runtime, including proxy and redirect behavior, and authenticate the managed child using a per-instance credential supported by the pinned build. [Core WebSocket](../../packages/spa-core/src/spa_core/api/server.py#L96) · [Model request](../../packages/spa-model/src/spa_model/openai_compat.py#L131) · [llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) |
| P2 | Integration lifecycle and credential removal | Settings and OAuth callbacks can launch overlapping MCP restarts through one mutable manager. Removing a key in a draft removes its saved secret immediately, while deleting the stored secret by RPC can leave a live server using the old credential. Serialize restarts, publish each tools/status snapshot atomically, and commit credential removal with the setting that removes it. [MCP restart](../../packages/spa-core/src/spa_core/app.py#L308) · [Secret removal](../../packages/spa-core/src/spa_core/app.py#L149) · [Settings key removal](../../companion/src/features/settings/pages/McpPage.svelte#L124) |
| P2 | Data durability | Invalid JSON can prevent startup. An initial audit or chat-write failure occurs before the agent's cleanup block, which can leave a task stuck busy. Chat switches and submissions also cross several individually locked operations. Add recovery for invalid config while preserving the original file, run task cleanup even on storage errors, and commit chat ownership and history changes with one synchronization boundary. [Config loading](../../packages/spa-core/src/spa_core/config/store.py#L30) · [Task cleanup](../../packages/spa-core/src/spa_core/agent/controller.py#L244) · [Chat switching](../../packages/spa-core/src/spa_core/agent/chats.py#L94) |
| P2 | Privacy and deletion | The audit log stores instruction, tool argument, tool result and answer text. Deleting a chat removes its SQLite records while the audit entries remain. MCP result masking covers reported tool errors, and successful results flow into model context and logging. Redact structured sensitive fields at the logging boundary, explicitly handle reflected credentials, and expose retention and deletion behavior to users. Match the approval UI's promise to the data each tool actually sends. [Agent logging](../../packages/spa-core/src/spa_core/agent/controller.py#L493) · [Audit log](../../packages/spa-core/src/spa_core/storage/audit.py#L29) · [MCP result handling](../../packages/spa-core/src/spa_core/integrations/mcp.py#L204) · [Chat removal](../../packages/spa-core/src/spa_core/storage/chats.py#L130) |
| P2 | Input size and resource limits | `read_file` clips after reading the document. Office extraction caps individual members and can still process many of them. ZIP extraction reads each member into memory and can leave partially extracted files. The audit viewer reads the entire log for its tail. Set cumulative input and time limits, stream bounded reads and extraction, and cap or rotate persisted logs. [File reader](../../packages/spa-core/src/spa_core/tools/builtin/files.py#L38) · [Office extraction](../../packages/spa-core/src/spa_core/tools/builtin/documents.py#L52) · [ZIP extraction](../../packages/spa-core/src/spa_core/tools/builtin/archive.py#L51) · [Audit tail](../../packages/spa-core/src/spa_core/storage/audit.py#L36) |
| P2 | Download lifecycle | The projector flow validates SHA-256 before replacing the final path. It uses expected size for progress but does not impose that limit while downloading, and it only checks the starting host before the standard redirect handling. Add byte and disk checks, expected HTTPS redirect policy, private staging and actionable retry or cancellation. Validate these before reusing the downloader for multi-GB GGUF weights. [Model file downloader](../../packages/spa-core/src/spa_core/runtime/downloads.py#L47) |
| P2 | Approval accuracy | `sensitive` displays as “Sends data out” even for tools that read the clipboard or act on a local app. The `reversible` label implies an undo mechanism, which many file actions lack. Keep risk, effect, egress, destination and any recovery option in the payload used both live and after reconnect. [Risk labels](../../companion/src/features/chat/format.ts#L3) · [Approval card](../../companion/src/features/chat/ApprovalCard.svelte#L19) |
| P3 | Protocol contracts | Python handlers coerce nested inputs with `str()` and `int()` and use open-ended dictionaries. TypeScript uses `any` for most requests, events and settings. Add shared contract fixtures and runtime validation for settings, state, approvals and events first. This gives the installer a concrete compatibility check across UI and core versions. [RPC handlers](../../packages/spa-core/src/spa_core/api/handlers.py#L73) · [Settings types](../../packages/spa-core/src/spa_core/config/settings.py#L324) · [Frontend request API](../../companion/src/core/client.svelte.ts#L113) |
| P3 | Preview and platform edges | The native placement code clamps position but keeps the full configured dimensions. The fixed chat height can exceed a small or high-DPI work area. GPU selection relies primarily on `nvidia-smi` on Windows, and the canned estimates need real device results. Add coverage for high-DPI layouts, multiple monitors, reduced motion, shortcut collisions and CPU-only first run. [Window dimensions](../../companion/src/windows/CompanionWindow.svelte#L17) · [Placement](../../companion/src-tauri/src/placement.rs#L39) · [Hardware probe](../../packages/spa-core/src/spa_core/runtime/hardware.py#L60) |

### Clean code and design fit

- **Preserve the composition root and dependency seams.** The `Application` constructor, backend protocol and scripted backend enable isolated checks. `Application` now owns settings updates, download callbacks, skill mutation, OAuth and service restarts, while `Agent` owns both orchestration and low-level execution details. Extract settings and lifecycle coordination where the race fixes need shared ownership. Keep the model loop and central policy directly traceable. [Application](../../packages/spa-core/src/spa_core/app.py#L43) · [Controller](../../packages/spa-core/src/spa_core/agent/controller.py#L97)
- **Make failures structured.** The controller decides success from exceptions, while some runners return strings describing a failed subprocess. A command with a nonzero exit code can therefore be logged as a successful tool interaction. The slash-skill path invokes the read-only skill tool directly and emits a finished event even if it caught `ToolFailed`. Use a shared result and error contract and a consistent policy-and-audit route for model-visible tool outcomes. [Tool execution](../../packages/spa-core/src/spa_core/agent/controller.py#L515) · [Shell status](../../packages/spa-core/src/spa_core/tools/builtin/shell.py#L81) · [Slash-skill path](../../packages/spa-core/src/spa_core/agent/controller.py#L341)
- **Treat settings and storage as versioned interfaces.** Appearance settings already include compatibility logic and validated options. Other fields are loaded through permissive dataclass assembly. Validate bounded numeric values and nested structures before saving, and add an explicit config version and upgrade tests before shipping a persistent installer. Preserve the local data location and test DPAPI behavior after reinstall with the same Windows account. [Settings loader](../../packages/spa-core/src/spa_core/config/settings.py#L360) · [DPAPI store](../../packages/spa-core/src/spa_core/storage/secrets.py#L74)
- **Separate tags and package construction from user data.** The existing lockfiles and dependency ADRs provide good build inputs. The release job should resolve runtime inputs from the lock, track redistribution notices for the freezer and inference runtime, and record enough metadata to reproduce the bundle from a tag. The release workflow and installed-app tests are still missing. [Python workspace](../../pyproject.toml#L19) · [Dependency decisions](../decisions/0022-eval-harness-dependencies.md) · [Current CI](../../.github/workflows/ci.yml#L20)

## Unused code and files

| Item | Assessment |
| --- | --- |
| `Agent.clear_history()` | No in-tree calls surfaced. New chats already go through `ChatSession` and `load_history()`. Check public compatibility before removal. [Definition](../../packages/spa-core/src/spa_core/agent/controller.py#L222) |
| `ChatSession.count()` | The wrapper has no in-tree callers. The chat store's count is a separate storage API. [Wrapper](../../packages/spa-core/src/spa_core/agent/chats.py#L127) |
| `Downloads.cancel()` and `Memory.close()` | These lifecycle methods lack production callers. Wire them into shutdown and the download UI where they provide needed behavior. [Download cancel](../../packages/spa-core/src/spa_core/runtime/downloads.py#L127) · [Memory close](../../packages/spa-core/src/spa_core/storage/memory.py#L73) |
| `Connection.started_here` and `Connection.data_dir` | The Rust connection result serializes them, while the frontend wrapper consumes port and token. Review these as unnecessary fields or give them a concrete caller. The core's independent state RPC already carries the app-data location. [Connection shape](../../companion/src-tauri/src/core_process.rs#L15) · [Frontend wrapper](../../companion/src/platform/window.ts#L21) |
| `new_skill_text()` | Python test fixtures use this helper and the Svelte editor creates its own Markdown. Retain it as a test helper or centralize generated skill text when changing that contract. [Definition](../../packages/spa-core/src/spa_core/storage/skills.py#L117) · [Test usage](../../packages/spa-core/tests/storage/test_skills.py#L45) |
| `chat.clear`, sprite previews, and experiment files | The RPC alias has a documented compatibility role. The sprite previews, icon source and experiment artifacts support generation, development or research. Keep these until a defined compatibility or archive decision changes their purpose. [RPC alias](../../packages/spa-core/src/spa_core/api/handlers.py#L84) · [Companion development assets](../../companion/README.md) · [Experiments](../../experiments/README.md) |

Reference searches can identify candidates across this tree. Imports via package entry points, RPC strings, Vite glob imports, generated assets and external callers require reachability checks before deleting files. The review supports targeted cleanup of small APIs and fields.

## Testing and release coverage

| Check | Result |
| --- | --- |
| `uv run --locked --no-sync pytest -q` | 306 passed in 41.10 seconds on the branch based on merged `main`, on Windows x64 with Python 3.12.12. |
| `uv run --locked --no-sync ruff check .` and `ruff format --check .` | Lint and formatting passed. |
| `uv run --locked --no-sync pyright` | Zero errors, warnings or information diagnostics. |
| `uv lock --check --offline` | Lockfile resolved successfully. uv warned that the `packages/*` workspace glob also sees `packages/README.md`. |
| `pnpm check` and `pnpm build` | Svelte reported zero errors and warnings. Vite built the production frontend. |
| `cargo fmt --check`, `cargo clippy --locked -- -D warnings`, `cargo test --locked` | Rust formatting, lint and test build passed. The native targets contain zero tests. Tauri reported matching Rust, JS API and CLI 2.13.0 versions. |
| `uv run --locked --no-sync python companion/art/generate.py --check` | Committed sprite assets matched the generator. |
| Targeted synthetic checks | Reproduced context trimming without progress, a second tool running after stop, and a WebSocket startup promise left pending after disconnect. |
| Git baseline | The reviewed tree at `19f57d7` matches the merged tree at `3e70d16`. |

The current CI runs Python on Windows and Ubuntu, checks the frontend, and compiles/lints the Rust shell. The evaluation harness tracks suite hashes, generation settings, timings and safety gate outcomes, which makes model comparisons reproducible. Its simulated world does not exercise the production controller and approval policy. Single-case tool scoring deliberately scores the first call, whereas production executes batches. The CLI can also exit successfully when a filtered run contains no safety gates. Release gating should require the expected gate set and a small suite through the real production controller, then verify the installed Windows application. [CI](../../.github/workflows/ci.yml#L20) · [Eval scoring](../../eval/src/spa_eval/scoring.py#L52) · [Gate result](../../eval/src/spa_eval/runner.py#L54) · [Simulated episodes](../../eval/src/spa_eval/episodes.py#L266)

Verification covered the developer checkout, local automated checks and synthetic failure cases. A clean-VM install, full pre-commit hook run, live model and desktop automation journeys, hosted OAuth, and measured installer size and hardware performance remain unverified.

## Implementation order

1. Investigate the Windows quit failure. Correct cancellation, context-loop termination, filesystem policy targets, settings concurrency, MCP identity and reconnect with focused regression tests.
2. Build the Windows x64 packaging experiment under the accepted packaging ADR. Freeze the core, stage llama.cpp, wire resource-relative startup and smoke-test the resulting NSIS build in a clean VM.
3. Add automatic first-run inference setup, installer lifecycle tests and a release job. Finish signing, update controls and data removal before public distribution.
