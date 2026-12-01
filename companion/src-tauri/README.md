# companion/src-tauri/

The Rust shell (ADR-0014): the transparent always-on-top window, tray menu, the global
kill-switch shortcut, the settings window, and starting/stopping the agent core (ADR-0024 §6).
`capabilities/default.json` grants the web view only what it needs. `icons/` is generated from
`app-icon.png` (made from the first idle frame) with `pnpm tauri icon src-tauri/app-icon.png -o src-tauri/icons`.
