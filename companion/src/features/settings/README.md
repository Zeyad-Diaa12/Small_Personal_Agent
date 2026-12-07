# companion/src/features/settings/

The settings pages. `store.svelte.ts` (`SettingsStore`) loads, edits and saves the settings;
`format.ts` has the navigation and labels; `form.css` is the shared form vocabulary, scoped under
`.settings`: panels, fields, rows, status chips (`.chip` with `ok`, `warn`, `bad`, `dark`) and tag
lists (`.tags`). Pages use these instead of their own copies, with colours from
`styles/tokens.css`. One component per page in `pages/`; reusable controls in `controls/`.
