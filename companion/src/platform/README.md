# companion/src/platform/

Typed wrappers for the Rust shell's Tauri commands (`window.ts`). The UI calls these and never
`invoke` directly, so command names and arguments live in one place.
