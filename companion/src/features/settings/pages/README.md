# companion/src/features/settings/pages/

One component per settings page or sub-tab. Each takes the `SettingsStore` as `store` and keeps its
own page-specific styles. To add a page: create it here, then register it in `SECTIONS` and
`resolveRoute` in `../format.ts` and render it in `windows/SettingsWindow.svelte`.

A `page#row` route (`shortcuts#summon`) scrolls to the element with `data-anchor="row"`, focuses
its `[data-focus]` control and outlines it in gold. `ShortcutsPage` saves each change at once;
global keys go stage → save → commit so the old keys keep working when a new one fails
(ADR-0062). `CompanionPage` (Character › Behavior) saves every control at once too.
