# companion/src/features/settings/pages/

One component per settings page. Each takes the `SettingsStore` as `store` and keeps its own
page-specific styles. To add a page: create it here, then add it to `NAV`/`TITLES` in
`../format.ts` and to `PAGES` in `windows/SettingsWindow.svelte`.
