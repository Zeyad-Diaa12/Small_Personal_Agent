# `companion/src/features/hud/`

Compact Companion Control Center HUD anchored beside the desktop character (ADR-0058, ADR-0059):

- `ControlHud.svelte` — compact command center triggered by global Summon or quick peek, with 1-click expand to full Chat.
- `ResourceStrip.svelte` — live RAM/VRAM/standby strip polling `runtime.resources` only while the HUD is open.
- `SelectionChip.svelte` — removable chip for ephemeral selected text captured on summon (shared with the Chat composer).
- `TaskStepsCard.svelte` — live running steps, Adaptive Effort status, and Pause/Resume/Stop controls.
- `UndoDrawer.svelte` — collapsible 1-click Undo drawer calling `tasks.undoable` and `task.undo` with explicit `chat_id` (shared with Chat).
