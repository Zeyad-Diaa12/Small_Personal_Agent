# companion/src-tauri/

The Rust shell (ADR-0014): the transparent always-on-top window, tray menu, the global
kill-switch shortcut, the settings window, and starting/stopping the agent core (ADR-0024 §6).
`capabilities/default.json` grants the web view only what it needs. `icons/` is generated from
`app-icon.png` (made from the first idle frame) with `pnpm tauri icon src-tauri/app-icon.png -o src-tauri/icons`.

`src/lib.rs` only builds the app; each concern has its own module: `core_process.rs` (start,
find and stop the core), `placement.rs` (window size and position, gliding to sleep, and
moving the window with the cursor while the user drags the character), `input.rs` (mouse
button and cursor state), `windows.rs` (settings, show/hide, quit), `tray.rs` (tray menu and
kill-switch shortcut), `attach.rs` (the Open dialog and reading an attached image, ADR-0049;
`tauri-plugin-dialog` is used from Rust only, and the web view has no dialog permission) and
`updater.rs` (checking for, downloading and installing a new version, ADR-0052;
`tauri-plugin-updater` is used from Rust only, and the web view has no updater permission).

The updater's public key is `plugins.updater.pubkey` in `tauri.conf.json`. The matching private
key is the repository secret `TAURI_SIGNING_PRIVATE_KEY` (with
`TAURI_SIGNING_PRIVATE_KEY_PASSWORD`); the release workflow signs each tagged installer with it.
