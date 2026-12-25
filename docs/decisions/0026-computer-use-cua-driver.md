# ADR-0026: Computer use through cua-driver

- **Status:** Accepted; item 1 (Install) superseded by [ADR-0039](0039-bundle-cua-driver.md);
  amended by [ADR-0066](0066-one-approval-per-app-and-asking-the-user.md) (a task grant can cover one
  app) and [ADR-0067](0067-using-the-real-mouse.md) (the real mouse);
  cua-driver's browser tools are held back since [ADR-0040](0040-browser-use.md) §5
- **Date:** 2026-12-02
- **Related:** implements the accessibility-tree step of [ADR-0017](0017-computer-use-perception.md);
  [ADR-0011](0011-tool-description-format.md) (tool format), [ADR-0012](0012-permission-approval-policy.md)
  (permissions), [ADR-0002](0002-license-apache-2.md) (licensing), [ADR-0005](0005-os-targets.md) (Windows first),
  [ADR-0025](0025-code-structure-and-layering.md) (`integrations/`)

## Context

ADR-0017 chose an accessibility-tree path for computer use on Windows, through UI Automation.
The preview's built-in tools can open files, web pages and apps, but they cannot work *inside* an
app window: clicking a button, filling a field, choosing a menu item.

Writing a UI Automation layer from scratch means a lot of native code: tree walking, pruning,
element patterns, input that works in the background, and per-toolkit quirks (Win32, WPF, UWP,
Electron). [cua-driver](https://github.com/trycua/cua) already does this. It is an MIT-licensed
Rust program that drives Windows apps through UI Automation, mostly without moving the user's
mouse, and serves its tools over MCP.

What we measured with cua-driver 0.28.2 on Windows 11 (2026-12-02):

- **Size:** its tool descriptions and schemas are about 24 KB for the 20 tools we considered.
  That is too much for a small model's context.
  - Many arguments are advanced: `target` objects with `oneOf`, element tokens, delivery
    modes, desktop scope, and macOS-only fields.
- **Window snapshots:** returned as a compact numbered text tree.
  - Usually a few hundred characters; about 6 KB for a busy window.
  - They also carry structured content that includes a `snapshot_id`.
  - Actions on an `element_index` require that `snapshot_id`.
- **Telemetry:** **on by default**, and it records an installation registration on first use.
  - It can be turned off and saved with `cua-driver telemetry disable`.
  - The environment variable `CUA_DRIVER_RS_TELEMETRY_ENABLED=0` also turns it off.
- **Update check:** the program checks GitHub for updates on its own. The environment variable
  `CUA_DRIVER_RS_UPDATE_CHECK=0` turns this off.
- **End-to-end:** SPA's adapter drove Calculator from start to finish. It read the window,
  clicked 7, +, 8 and =, and read "Display is 15".

## Options considered

### Option A: write SPA's own UI Automation layer (Python `comtypes` or Rust)
- **Pros:** full control, no outside program, no telemetry to manage.
- **Cons:**
  - Months of platform work before the agent can press a button.
  - Every app-toolkit quirk is ours to find.
  - Adds a native dependency to the core.

### Option B: cua-driver as an MCP server that SPA manages (chosen)
- **Pros:**
  - Mature UI Automation code, background input, and a compact tree format.
  - MIT license, compatible with Apache-2.0.
  - It is a separate program the user installs, so SPA does not bundle or redistribute it.
- **Cons:**
  - Its defaults are not local-first (telemetry, update check), and SPA must override them
    every time.
  - Its tool surface is large and changes between versions.
  - It is one more program the user has to install.

### Option C: a different computer-use MCP server
- **Pros:** same integration shape as Option B.
- **Cons:** the ones we looked at are mostly screenshot-and-coordinates based (needs vision,
  ADR-0017 step 3), macOS-first, or less mature on Windows.

## Decision

Use **cua-driver**, run by SPA as a **managed MCP server** named `computer`. It is **off by
default** and the user turns it on in Settings → Computer use.

1. **Install:** the user installs cua-driver with its own installer. SPA never downloads, installs
   or updates it. SPA finds it on `PATH` or in its default install folder.
2. **Privacy, checked on every start:**
   - Every cua-driver process SPA starts gets `CUA_DRIVER_RS_TELEMETRY_ENABLED=0` and
     `CUA_DRIVER_RS_UPDATE_CHECK=0`.
   - Before each start, SPA also runs `telemetry disable` and then reads `telemetry status`.
   - If telemetry cannot be confirmed off, computer use does not start, and the settings page
     says why.
3. **Managed, not configured:**
   - The server entry, its command and its adapter come from SPA's code, never from the user's
     MCP list. The name `computer` is reserved.
   - A user server with that name is refused, so it cannot inherit the risk map.
4. **Allowlisted tools and arguments** (in `integrations/cua.py`):
   - **read_only:** `list_apps`, `list_windows`, `get_window_state`.
   - **sensitive:** `bring_to_front`, `click`, `scroll`, `type_text`, `set_value`, `press_key`,
     `hotkey`, `invoke_menu`, `set_window_frame`.
   - **destructive:** `kill_app`.
   - **Never exposed:** everything else, including screenshots and zoom, recording,
     configuration, updates, sessions, browser control, and cua-driver's `launch_app`. Apps
     start through the built-in `launch_app`, which refuses shells.
   - SPA writes each tool's description and offers only the listed arguments. Coordinates are
     not offered, because without screenshots the model has none.
   - The specs come to about 6 KB.
5. **Window actions are granted for one task at most.**
   - Window actions can reach anything the user can, such as typing into a terminal window.
   - So the approval card offers "once" and "this task", never "always". The settings screen
     cannot save an "always allow" for them.
   - `kill_app` asks every time.
6. **No screenshots:**
   - `get_window_state` always runs with `include_screenshot=false`, an accessibility tree only,
     and capped size (400 elements, depth 16).
   - Results are text, clipped to 6,000 characters before the model, history or audit log see
     them.
   - Structured content goes only to the adapter, which keeps just the snapshot id.
7. **Snapshots are SPA's job:**
   - SPA remembers the latest `snapshot_id` of each window and adds it to actions, so the model
     handles only element numbers.
   - An action on a window SPA has not read yet fails with "read this window first".
8. **Private windows are off-limits** (ADR-0017 §3):
   - This covers password managers, Windows sign-in, credential and UAC prompts, and
     InPrivate/Incognito windows.
   - They are removed from window and app lists, and refused as targets.
   - The check asks Windows itself for the owning program and window title, so a guessed id is
     checked too.
9. The companion shows its **computer use** prop while these tools run (ADR-0021). The kill
   switch stops the task as for any tool.

## Consequences

- SPA can work inside apps without a vision model, on T1 hardware.
- Computer use depends on a third-party program. A cua-driver update can change tool names or
  arguments; a renamed tool simply disappears from the allowlist rather than gaining a risk
  nobody chose.
- The private-window list is a fixed starting set. A per-application allowlist chosen by the
  user (ADR-0017 §3) is still to do; until then, each action asks unless granted for the task.
- Some UWP apps ignore synthesized key combinations (for example `alt+f4` on Calculator).
  cua-driver's error says so, and the model can click instead.
- **Revisit triggers:**
  - cua-driver changes its license, or turns telemetry back on despite these settings.
  - Its tool surface changes enough that the allowlist stops working.
  - A user-chosen app allowlist is designed.
  - SPA's own UI Automation layer becomes worth its cost.

**Note (2026-12-02, ADR-0029):** cua-driver is now 0.71.1, with 63 tools. SPA offers all of
them except seven it holds back (installers, update checks, recordings, `set_config`). A core
set of about 10 is sent every step; the rest are loaded through `find_tools`. The allowlist in
§4 above became the catalog in `integrations/cua_tools.py`. Actions in 0.71 take an
`element_token`, which SPA builds from the newest snapshot, so the model still passes an
element number. Telemetry and update checks are still forced off.

**Note (2026-12-03, ADR-0035):** a real-app test showed a 4B model mixing up row numbers with
labels. Actions now also take a control's label, report what they hit and what changed (a diff
read), default to the window read last, and take screenshot points only for a screenshot the
model saw. See [ADR-0035](0035-grounded-computer-use.md).

**Note (2026-12-05):** SPA starts the driver as `cua-driver mcp --no-overlay`. The driver's
cursor overlay glided to where it guessed a control was, while the input went to the control
itself through UI Automation; on another PC it stopped short of what was clicked, which looked
like missed clicks. The companion already shows what SPA does (ADR-0021).

**Note (2026-12-25, ADR-0081):** the driver captures the main display only. With more than one display SPA
takes the pictures itself, and it adds the open tabs to the driver's window lists and reads.
