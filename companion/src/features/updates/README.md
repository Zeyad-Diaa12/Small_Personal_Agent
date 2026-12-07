# companion/src/features/updates/

New versions of SPA ([ADR-0052](../../../../docs/decisions/0052-in-app-updates.md)).
`updates.svelte.ts` holds what the last check found, runs the once-a-day check when the user
left it on, and starts an install only when the user presses **Install and restart**. The Rust
shell does the work (`src-tauri/src/updater.rs`); the commands are wrapped in
`platform/updates.ts`.
