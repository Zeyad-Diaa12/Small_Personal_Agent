# companion/src/

The companion UI (Svelte 5 + TypeScript). `Companion.svelte` is the transparent main window
(character, chat, approvals); `Settings.svelte` is the settings window (`#settings`).
`lib/core.svelte.ts` is the ADR-0013 client and derives the character state from real events
only; `lib/Sprite.svelte` draws the sprite sheets.
