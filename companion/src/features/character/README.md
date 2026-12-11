# companion/src/features/character/

The character: `Sprite` (draws the sheets), `Character` (sprite, reaction motion, shadow),
`SpeechBubble`, `ChatBadge`, `CharacterMenu`, `NoticeBubble` (proactive notices) and
`ShortcutNotice` (a global key that didn't work at startup, ADR-0062; never a chat message). These only draw; input goes to the window
through callbacks. `appearance.ts` paints and stacks the indexed sheets for the user's look;
`look.svelte.ts` holds the saved look every `Sprite` in a window shows.
