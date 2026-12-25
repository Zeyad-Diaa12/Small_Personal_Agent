# companion/src/features/settings/mcp/

Parts of the Services (MCP) settings page (`../pages/McpPage.svelte`, ADR-0011, ADR-0031,
ADR-0068). `McpPage.svelte` loads data, listens to core events and wires actions; each file here
owns one piece of the page and its scoped styles.

| File | What it owns |
|------|--------------|
| `mcpLogic.ts` | Pure helpers for URL/host checks, status chips, catalog filtering, tool listing and registry status sync |
| `mcpLogic.test.ts` | Node tests for `mcpLogic.ts` and `authModes.ts` |
| `ownApp.ts` | Pure helpers for return addresses, cross-site checks, permission lists, change warnings, field preservation, and connect params |
| `ownApp.test.ts` | Node tests for `ownApp.ts` |
| `authModes.ts` | Descriptor list and helpers for manual URL server sign-in modes (`none`, `oauth`, `own_app`, `service`) |
| `ReturnAddress.svelte` | Exact local callback URL display with copy button and optional `localhost` switch |
| `ScopesEditor.svelte` | One-permission-per-line textarea with clickable server-offered permissions and filter box |
| `OwnAppSecretField.svelte` | Form-local client secret field or `Saved` state with Replace and confirmed Remove |
| `SignInServerBox.svelte` | Sign-in server lookup, loading/cancel state, cross-site note, and confirmation box |
| `OwnAppSetupForm.svelte` | Numbered setup guide for marketplace `own_app` entries |
| `ServerList.svelte` | "Your servers" section, empty state, and show-all toggle |
| `ServerCard.svelte` | One configured server row, host confirmation alert, and expandable edit form |
| `ServerKeys.svelte` | Encrypted environment-variable or header key list and add form |
| `ServerSignIn.svelte` | Sign-in mode switcher and browser sign-in status controls for URL servers |
| `ServerToolsDrawer.svelte` | Collapsible tool list with filter box and parameter pills |
| `MarketplaceSection.svelte` | "Find a server" section, offline catalog search, category bar, and unsupported details |
| `MarketplaceCard.svelte` | One catalog or registry card with its connect, key-entry, waiting, and error states |
| `RegistrySearch.svelte` | Opt-in official MCP Registry error callout and results region |
