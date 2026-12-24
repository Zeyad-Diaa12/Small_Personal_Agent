# companion/src-tauri/

The Rust shell (ADR-0014): the transparent always-on-top window, tray menu, the global keys
(Summon and Stop everything, ADR-0062), the settings window, and starting/stopping the agent
core (ADR-0024 §6). `capabilities/default.json` grants the web view only what it needs;
`capabilities/pointer.json` lets the pointer window only listen for events. `icons/`
is generated from `app-icon.png` (made from the first idle frame) with `pnpm tauri icon
src-tauri/app-icon.png -o src-tauri/icons`.

`src/lib.rs` only builds the app; each concern has its own module: `core_process.rs` (start,
find and stop the core), `placement.rs` (window size and position, gliding to sleep, and moving
the window with the cursor while the user drags the character), `input.rs` (mouse button and
cursor state), `windows.rs` (settings, show/hide, quit), `tray.rs` (tray menu, whose "Stop the
agent" label names the live stop key), `shortcuts.rs` (the key rules every action's key must
pass, and the global keys: a new key is registered before the old one is released, and the stop
key is cached in `shortcuts.json` in SPA's data folder so it works at startup, trying the cached
key, then the default, then a free key it finds for this session only), `summon.rs` (what the
Summon key may read, ADR-0059), `pointer.rs` (SPA's own pointer during computer use, ADR-0071:
a window that is never focused, lets every click through, is left out of screen captures, glides
to the control and hides after the last action), `attach.rs` (the Open dialog and reading an attached image,
ADR-0049; `tauri-plugin-dialog` is used from Rust only, and the web view has no dialog
permission) and `updater.rs` (checking for, downloading and installing a new version, ADR-0052;
`tauri-plugin-updater` is used from Rust only, and the web view has no updater permission).

The updater's public key is `plugins.updater.pubkey` in `tauri.conf.json`. The matching private
key is `TAURI_SIGNING_PRIVATE_KEY` (with `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`), used only by the
release workflow's `sign-update` job after the build and smoke test finish. To keep the key out
of build runners, create a GitHub environment named `release-signing`, limit it to tags matching
`v*`, move both secrets into that environment, and delete the repository-level copies.
