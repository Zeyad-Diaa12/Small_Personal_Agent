# companion/

The SPA desktop companion: the small pixel-art character that shows what the agent is
really doing ([ADR-0021](../docs/decisions/0021-character-design-direction.md),
[ADR-0023](../docs/decisions/0023-companion-sprite-size.md)), plus the chat, approval cards and
settings. Built with Tauri 2 and Svelte 5 ([ADR-0014](../docs/decisions/0014-companion-ui-tauri.md),
[ADR-0024](../docs/decisions/0024-first-preview-runtime.md)).

**Status:** first preview. The companion starts the agent core
([`packages/spa-core`](../packages/spa-core/)) and talks to it only over the ADR-0013 WebSocket.
The character's animation comes only from the core's real events.

| Path | What belongs there |
|------|--------------------|
| [src/](src/) | Svelte + TypeScript UI: character, chat, approvals, settings window |
| [src-tauri/](src-tauri/) | Rust shell: transparent window, tray, global shortcuts (Summon, Stop everything; ADR-0062), starting the core |
| [art/](art/) | Source of the art: the generator and the hand-drawn pixel grids |
| [assets/](assets/) | Exported files the app bundles (sprite sheets + JSON) |
| [dev/](dev/) | Development tools, such as the sprite preview page; never shipped |

## Run the preview (Windows)

Needs Rust (rustup), the MSVC build tools, Node.js with pnpm and uv.

```powershell
cd companion
pnpm install
pnpm tauri dev
```

On first start, Settings opens to **Getting started** when inference needs setup. On Windows x64, choose a
working model and approve the displayed download. SPA verifies the files, installs the pinned
llama.cpp runtime if needed and starts the model. **Use existing files** opens the local GGUF
and llama-server fields. Setup can pause and resume downloads and reuse verified SPA-managed models. The walkthrough explains approvals and opens a first chat when the model is ready. Stop the agent from the tray, the chat, or the Stop everything key (**Ctrl+Alt+Shift+K** by default; change it in Settings › Shortcuts).

The [Windows installer experiment](../experiments/2026-12-03-windows-installer/README.md)
stages a frozen core, llama.cpp and WebView2 in a single NSIS setup executable. See the [Windows quick start](../docs/windows-quick-start.md) for the tester instructions.

- **Window:** when the chat is closed, the window is only as big as the character, so it never
  blocks clicks on the desktop. The chat opens beside the character, on the side facing the
  middle of the screen, and switches sides when you drag the character across.
- **Mouse:** click (a random reaction, never the same twice running: poke, giggle, surprise,
  laugh, cheer or hearts), double-click (open or close the chat), three quick clicks (a pat),
  many clicks (dizzy), drag (picked up: it either flails or enjoys the ride until you let go,
  then lands), right-click (menu: chat, sleep, settings, quit). These answer only the user's
  input; everything else the character does comes from the core's events.
- **Words and opacity:** it may say a short line when clicked, carried or left alone, as often as
  "Says things" in Settings → Companion allows; no line claims work. The same page sets how
  see-through it is (30–100%); it turns solid under the mouse.
- **Sleep:** after the idle time set in Settings → Companion (default 5 minutes, or never), the
  character walks to the chosen corner, climbs into its bed (headboard, quilt, decorations, an effect
  around it and colours, set in Settings → Appearance → Bed) with a random goodnight word and dims into night colours; in a bottom corner the bed stands on the taskbar. It never sleeps while a task runs or
  an approval waits; an approval wakes it (it walks back) and opens the chat. Click it to wake it.
- Approval cards show the tool, its exact arguments, the risk and whether data leaves the
  computer. Actions that cannot be undone offer only "Allow once".
- Settings → Model shows the detected hardware and offers Light, Balanced (recommended) and
  High setups for Qwen 3.5 or Gemma 4.
- The core keeps its files in `%LOCALAPPDATA%\SPA` (settings, audit log, memory).

From `companion/`, run `pnpm check` for Svelte diagnostics and `pnpm test` for the TypeScript
tests. CI uses Node 22. Run `pnpm build` before the Rust checks in `src-tauri/` so Tauri can
embed the web assets. Run `cargo fmt --check`, `cargo clippy --locked -- -D warnings` and
`cargo test --locked` there.

## Front-end dependencies

| Package | Purpose | License |
|---------|---------|---------|
| `@tauri-apps/api` | Calls into the Rust shell | MIT OR Apache-2.0 |
| `@tauri-apps/cli` (dev) | Build and dev runner | MIT OR Apache-2.0 |
| `svelte`, `svelte-check`, `@sveltejs/vite-plugin-svelte`, `@tsconfig/svelte` (dev) | UI framework and type checks | MIT |
| `vite` (dev) | Dev server and bundler | MIT |
| `typescript` (dev, 5.x; svelte-check does not support 7 yet) | Types | Apache-2.0 |

Rust crates: `tauri`, `tauri-build`, `tauri-plugin-global-shortcut` (MIT OR Apache-2.0),
`serde`, `serde_json` (MIT OR Apache-2.0). `.npmrc` sets `node-linker=hoisted` because exFAT
drives do not support symlinks.

Regenerate the art from the repository root (Python ≥3.12, standard library only):

```powershell
python companion/art/generate.py
```

All art is original and licensed with the project (Apache-2.0, ADR-0002).
