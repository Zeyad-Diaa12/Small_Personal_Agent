# companion/src/platform/

Typed wrappers for the Rust shell's Tauri commands. The UI calls these and never `invoke`
directly, so command names and arguments live in one place.

- `window.ts`: window placement, drag, Settings, attachments, Summon options (`set_summon_options`).
- `updates.ts`: in-app updates (ADR-0052).
- `shortcuts.svelte.ts`: the keys for SPA's actions (ADR-0062). The action table, the one key
  grammar (`formatCombo`, `matchesCombo`, names from `KeyboardEvent.code`), the `shortcut_*`
  commands (stage, commit, abort, probe, check, recording, status), and the live store every
  window reads key labels from (`shortcutLabel("stop_all")`). Never write a key in a label by
  hand: read it here, so a changed key shows everywhere.
