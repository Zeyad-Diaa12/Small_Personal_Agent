# companion/src/features/settings/

The settings pages. `store.svelte.ts` (`SettingsStore`) loads, edits and saves the settings;
`nav.ts` defines the hierarchical sidebar navigation tree and route aliases while `format.ts`
re-exports the navigation helpers and labels; `form.css` is the shared form vocabulary, scoped under
`.settings`: panels, fields, rows, status chips (`.chip` with `ok`, `warn`, `bad`, `dark`) and tag
lists (`.tags`). Pages use these instead of their own copies, with colours from
`styles/tokens.css`. One component per page in `pages/`; reusable controls in `controls/`.

The MCP page's icons are bundled in `mcpIcons.ts` (ADR-0068): marks copied from Simple Icons 16.40.0
(CC0-1.0; trademarks of their owners) and original glyphs, keyed by catalog id. A new catalog entry
needs one; `mcpIcons.test.ts` fails without it. Links to other sites go through the core
(`mcp.open_link`), because the web view opens no new windows.
